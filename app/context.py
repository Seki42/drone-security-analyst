"""One state transition per accepted frame. This module never reads a scenario or the archive."""
from collections import Counter
from datetime import datetime

from pydantic import BaseModel, Field

from app.policy import (
    LOITER_SECONDS, LOW_BATTERY, MAX_GAP_SECONDS, RECOVERED_BATTERY, RESTRICTED_ZONES,
    VEHICLES, after_hours,
)


class Track(BaseModel):
    track_id: str
    object_type: str
    first_seen: dict
    last_seen: dict
    last_action: str
    last_zone: str | None
    entries: list[dict] = Field(default_factory=list)
    exits: list[dict] = Field(default_factory=list)
    visit_open: bool = False

    def public_state(self, cursor: int) -> dict:
        return {
            **self.model_dump(),
            'visit_count': len(self.entries),
            'observed_now': self.last_seen['frame_id'] == cursor and self.last_action != 'exit',
        }


class Memory(BaseModel):
    tracks: dict[str, Track] = Field(default_factory=dict)
    # Only continuously eligible people survive into the next frame.
    presence: dict[str, list[dict]] = Field(default_factory=dict)
    active: dict[str, dict] = Field(default_factory=dict)
    alert_count: int = 0

    def public_state(self, cursor: int) -> dict:
        return {
            'tracks': [track.public_state(cursor) for track in self.tracks.values()],
            'presence': [
                {'track_id': label, 'since': refs[0], 'duration_seconds': duration(refs)}
                for label, refs in self.presence.items()
            ],
            'active_alerts': list(self.active.values()),
            'alert_count': self.alert_count,
        }


def duration(refs: list[dict]) -> float:
    first, last = (datetime.fromisoformat(ref['timestamp']) for ref in (refs[0], refs[-1]))
    return (last - first).total_seconds()


def reference(frame: dict) -> dict:
    return {'frame_id': frame['frame_id'], 'timestamp': frame['timestamp']}


def compatible_types(known: str, observed: str) -> bool:
    if known == observed:
        return True
    # A generic vehicle description is compatible with its explicitly labeled subtype.
    return 'vehicle' in (known, observed) and {known, observed} <= VEHICLES


def record_track(memory: Memory, observation: dict, ref: dict) -> Track:
    label = observation['track_id']
    track = memory.tracks.get(label)
    if track is None:
        track = Track(
            track_id=label, object_type=observation['object_type'], first_seen=ref, last_seen=ref,
            last_action=observation['action'], last_zone=observation['object_zone'],
        )
        memory.tracks[label] = track
    elif track.object_type == 'vehicle':
        track.object_type = observation['object_type']
    track.last_action = observation['action']
    track.last_zone = observation['object_zone']
    track.last_seen = ref
    if track.last_action == 'exit':
        track.exits.append(ref)
        track.visit_open = False
    elif track.last_action == 'enter' and not track.visit_open:
        track.entries.append(ref)
        track.visit_open = True
    return track


class FrameAnalysis:
    def __init__(self, memory: Memory, frame: dict, property_timezone: str):
        self.memory = memory
        self.frame = frame
        self.ref = reference(frame)
        self.night = after_hours(datetime.fromisoformat(frame['timestamp']), property_timezone)
        self.events = []
        self.opened = []
        self.resolved = []

    def event(self, kind: str, message: str, zone: str | None, track_id: str | None = None,
              *, evidence: list[dict] | None = None, severity: str = 'INFO', **details) -> None:
        self.events.append({
            **self.ref, 'kind': kind, 'message': message, 'zone': zone, 'track_id': track_id,
            'severity': severity, 'evidence': evidence or [self.ref], **details,
        })

    def trigger(self, key: str, rule: str, severity: str, zone: str, reason: str, recommendation: str,
                *, label: str | None = None, evidence: list[dict] | None = None) -> None:
        if key in self.memory.active:
            return
        refs = evidence or [self.ref]
        alert = {
            'alert_id': f"{key}:{self.ref['frame_id']}", 'rule_id': rule, 'severity': severity,
            'status': 'active', 'zone': zone, 'track_id': label, 'reason': reason,
            'recommendation': recommendation, 'started_at': refs[0]['timestamp'],
            'triggered_at': self.ref['timestamp'], 'frame_id': self.ref['frame_id'],
            'resolved_at': None, 'resolution': None, 'evidence': refs,
        }
        self.memory.active[key] = alert
        self.memory.alert_count += 1
        self.opened.append(alert)
        self.event('alert_opened', reason, zone, label, severity=severity, evidence=refs,
                   alert_id=alert['alert_id'], rule_id=rule)

    def resolve(self, key: str, reason: str, zone: str | None = None) -> None:
        alert = self.memory.active.pop(key, None)
        if alert is None:
            return
        location = zone or alert['zone']
        closed = {
            **alert, 'status': 'resolved', 'resolved_at': self.ref['timestamp'],
            'resolution': {'reason': reason, 'zone': location, **self.ref},
            'evidence': [*alert['evidence'], self.ref],
        }
        self.resolved.append(closed)
        self.event('alert_resolved', reason, location, alert['track_id'], evidence=closed['evidence'],
                   alert_id=alert['alert_id'], rule_id=alert['rule_id'])

    def observe(self, observation: dict, ambiguous: bool) -> None:
        label = observation['track_id']
        zone = observation['object_zone']
        action = observation['action']
        obj = observation['object_type']
        subject = observation['descriptor']
        if label:
            subject += f' [{label}]'
        place = f'at {zone}' if zone else 'with location unknown'
        if ambiguous:
            self.event('ambiguous', f'Conflicting observations for {subject} {place}.', zone, label)
            return
        kind = 'observation'
        evidence = [self.ref]
        verb = {'enter': 'entered', 'exit': 'exited', 'present': 'observed'}.get(action, action)
        message = f'{subject} {verb} {place}.'
        if label and obj != 'smoke':
            track = record_track(self.memory, observation, self.ref)
            if action == 'enter' and track.entries[-1] == self.ref:
                kind = 'entry'
                message = f'{subject} entered {place}.'
                if len(track.entries) > 1 and obj in VEHICLES:
                    kind = 'repeat_visit'
                    message = f'{subject} returned for visit {len(track.entries)} {place} after an explicit exit.'
                    evidence = [track.entries[-2], track.exits[-1], self.ref]
            elif action == 'enter':
                message = f'{subject} seen again {place} during the same visit.'
            elif action == 'exit':
                kind = 'exit'
                message = f'{subject} exited {place}.'
            elif track.first_seen != self.ref:
                kind = 'sighting'
                message = f'{subject} seen again {place} ({action}).'
        self.event(kind, message, zone, label, evidence=evidence, object_type=obj, action=action,
                   rule_id='R2' if kind == 'repeat_visit' else None,
                   descriptor=observation['descriptor'], association=observation['association'])

    def assess_presence(self, people: dict[str, str], previous_zones: dict[str, str | None]) -> None:
        for label, refs in list(self.memory.presence.items()):
            if label not in people or people[label] != previous_zones[label]:
                self.resolve(f'R1:{label}', f'Continuous after-hours evidence for {label} at {previous_zones[label]} ended.')
                del self.memory.presence[label]
            elif duration([refs[-1], self.ref]) > MAX_GAP_SECONDS:
                self.resolve(f'R1:{label}', f'The observation gap for {label} exceeded {MAX_GAP_SECONDS} seconds.')
                del self.memory.presence[label]

        for label, zone in people.items():
            refs = self.memory.presence.setdefault(label, [])
            refs.append(self.ref)
            seconds = duration(refs)
            if seconds >= LOITER_SECONDS and f'R1:{label}' not in self.memory.active:
                self.trigger(
                    f'R1:{label}', 'R1', 'WARNING', zone,
                    f'{label} observed at {zone} for {seconds:.12g} seconds after hours '
                    f'with gaps of at most {MAX_GAP_SECONDS} seconds (threshold {LOITER_SECONDS} seconds).',
                    'Review the observations, verify access context and notify security staff if appropriate.',
                    label=label, evidence=list(refs),
                )

    def assess_smoke(self, zones: set[str]) -> None:
        for key, alert in list(self.memory.active.items()):
            if alert['rule_id'] == 'R4' and alert['zone'] not in zones:
                self.resolve(key, f"No continuing affirmative smoke report at {alert['zone']} in this frame.")
        for zone in sorted(zones):
            self.trigger(
                f'R4:{zone}', 'R4', 'HIGH', zone, f'The caption reports potential smoke at {zone}.',
                'Verify the report and alert appropriate onsite safety personnel.',
            )

    def assess_battery(self) -> None:
        telemetry = self.frame['telemetry']
        level = telemetry['battery_pct']
        zone = telemetry['drone_zone']
        if level <= LOW_BATTERY:
            self.trigger(
                'R3', 'R3', 'WARNING', zone,
                f'Drone battery at {zone} is {level:g}% (warning threshold {LOW_BATTERY}% or lower).',
                'Have the operator verify power and consider a safe return or docking per procedure.',
            )
        elif level > RECOVERED_BATTERY:
            self.resolve('R3', f'Battery recovered to {level:g}% at {zone}, above {RECOVERED_BATTERY}%.', zone)

    def apply(self) -> dict:
        observations = self.frame['observations']
        labels = Counter(obs['track_id'] for obs in observations if obs['track_id'])
        previous_zones = {label: self.memory.tracks[label].last_zone for label in self.memory.presence}
        people = {}
        smoke_zones = set()
        for obs in observations:
            label = obs['track_id']
            zone = obs['object_zone']
            obj = obs['object_type']
            previous = self.memory.tracks.get(label)
            ambiguous = labels[label] > 1 or (previous is not None and not compatible_types(previous.object_type, obj))
            self.observe(obs, ambiguous)
            if ambiguous:
                continue
            if obj == 'person' and label and zone in RESTRICTED_ZONES and self.night and obs['action'] != 'exit':
                people[label] = zone
            if obj == 'smoke' and zone and obs['action'] != 'cleared':
                smoke_zones.add(zone)

        if not observations:
            self.event('unclassified', 'No affirmative object activity extracted from this caption.', None)
        self.assess_presence(people, previous_zones)
        self.assess_smoke(smoke_zones)
        self.assess_battery()
        return {'events': self.events, 'new_alerts': self.opened, 'resolved_alerts': self.resolved}
