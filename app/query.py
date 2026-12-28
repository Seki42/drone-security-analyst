"""Small, explicit question grammar over a single snapshot of processed evidence."""
import re
from collections import Counter
from datetime import datetime

from app.extractor import ZONES
from app.policy import VEHICLES

LABEL = r'([a-z0-9][a-z0-9_-]{0,31})'
VISITS = [
    re.compile(r'(?:how many )?(?:distinct )?visits (?:for|by) (?:vehicle |truck |track )?' + LABEL),
    re.compile(r'how many (?:distinct )?visits did (?:vehicle |truck |track )?' + LABEL + r' make'),
    re.compile(r'how many times did (?:vehicle |truck |track )?' + LABEL + r' (?:enter|visit|arrive)(?: the property)?'),
]
ALERT_QUESTION = re.compile(
    r'(?:(?:why did|why was|show|list|what|which|explain) )?(?:the |a |there (?:a |an )?)?'
    r'(?:(main gate|gate|loitering|low battery|battery|smoke) )?alerts?'
    r'(?: trigger| fire| fired| triggered| (?:were|have been) (?:raised|triggered)| so far| are active)?(?: and why)?'
)
ALERT_RULES = {
    'gate': 'R1', 'main gate': 'R1', 'loitering': 'R1', 'battery': 'R3', 'low battery': 'R3', 'smoke': 'R4',
}
SEEN = {'what objects appeared', 'which objects appeared', 'objects seen', 'what objects were seen',
        'what objects were present', 'which objects were present', 'which objects have been seen',
        'which objects were seen', 'what objects have been seen', 'what have you seen'}
PRESENT = {'which objects are present', 'what objects are present', 'what is visible now', 'objects present'}
SUMMARY = {'summary', 'summarize', 'summarise', 'session summary', 'summarize this run', 'summarize the run'}
PLACES = {zone.casefold(): zone for zone in ZONES.values()}
ACTIVITY = re.compile(r'(?:what happened|(?:show )?activity)(?: (?:at|in|near) (.+))?')
HELP = ('Ask which objects are present, what objects were seen, how many visits for a track ID, '
        'why an alert triggered, what happened in a site zone, or request a summary.')


def citations(items: list[dict]) -> list[dict]:
    by_id = {item['frame_id']: {'frame_id': item['frame_id'], 'timestamp': item['timestamp']} for item in items}
    return [by_id[key] for key in sorted(by_id)]


def summary(events: list[dict], alerts: list[dict]) -> dict:
    refs = citations(events)
    if not refs:
        return {'summary': 'Process a frame to begin the session summary.', 'evidence': []}
    types = Counter(event['object_type'] for event in events
                    if 'object_type' in event and event['action'] != 'cleared')
    entries = sum(event['kind'] in {'entry', 'repeat_visit'} and event['object_type'] in VEHICLES
                  for event in events)
    active = sum(alert['status'] == 'active' for alert in alerts)
    observed = ', '.join(f"{count} {name} observation{'s' if count != 1 else ''}"
                         for name, count in types.items()) or 'no supported object observations'
    sentence = (
        f"Across {len(refs)} processed frame{'s' if len(refs) != 1 else ''}, the run recorded {observed}, with "
        f"{entries} explicit vehicle {'entry' if entries == 1 else 'entries'} and "
        f"{len(alerts)} alert{'s' if len(alerts) != 1 else ''} ({active} active)."
    )
    return {'summary': sentence, 'evidence': refs}


def answer(intent: str, text: str, evidence: list[dict]) -> dict:
    return {'intent': intent, 'supported': intent != 'unsupported', 'answer': text, 'evidence': citations(evidence)}


def visits(label: str, events: list[dict]) -> dict:
    matches = [event for event in events if event.get('object_type') in VEHICLES
               and event['track_id'] and event['track_id'].casefold() == label]
    ids = {event['track_id'] for event in matches}
    if len(ids) != 1:
        return answer('visits', 'No unique vehicle track matches that label in the processed frames.', [])
    entries = [event for event in matches if event['kind'] in {'entry', 'repeat_visit'}]
    refs = [ref for event in entries for ref in event['evidence']] or matches
    count = len(entries)
    return answer('visits', f"{ids.pop()} has {count} distinct visit{'s' if count != 1 else ''} "
                  'supported by explicit entries.', refs)


def objects(events: list[dict], current: bool) -> dict:
    latest = events[-1]['frame_id']
    observations = [event for event in events if 'object_type' in event and event['action'] != 'cleared'
                    and (not current or (event['frame_id'] == latest and event['action'] != 'exit'))]
    where = 'in the latest frame' if current else 'in the processed frames'
    if not observations:
        refs = [events[-1]] if current else events
        return answer('objects', f'No supported object observations {where}.', refs)
    names = []
    for event in observations:
        name = event['object_type']
        if event['track_id']:
            name += f" [{event['track_id']}]"
        names.append(name)
    unique = list(dict.fromkeys(names))
    listing = ', '.join(unique[:20])
    if len(unique) > 20:
        listing += f' and {len(unique) - 20} more labels or types'
    return answer('objects', f'Observed {where} — {listing}.', observations)


def alert_answer(alerts: list[dict], rule: str | None, active_only: bool) -> dict:
    matches = [alert for alert in alerts if (rule is None or alert['rule_id'] == rule)
               and (not active_only or alert['status'] == 'active')]
    if not matches:
        return answer('alerts', 'No matching alert in the processed evidence.', [])
    lines = []
    for item in matches[-10:]:
        status = 'active'
        if item['status'] == 'resolved':
            status = 'battery recovered' if item['rule_id'] == 'R3' else 'evidence ended, physical status unverified'
        lines.append(f"{item['triggered_at']} ({status}) — {item['reason']}")
    if len(matches) > 10:
        lines.insert(0, f'Showing the latest 10 of {len(matches)} matching alerts.')
    return answer('alerts', ' '.join(lines), [ref for item in matches[-10:] for ref in item['evidence']])


def activity(events: list[dict], zone: str | None, start: datetime | None, end: datetime | None) -> dict:
    matches = []
    for event in events:
        instant = datetime.fromisoformat(event['timestamp'])
        if (start and instant < start) or (end and instant > end):
            continue
        if zone and event['zone'] != zone:
            continue
        if event['kind'] != 'unclassified':
            matches.append(event)
    if not matches:
        return answer('activity', 'No matching activity in the processed frames.', [])
    lines = [f"{event['timestamp']} — {event['message']}" for event in matches[:10]]
    if len(matches) > 10:
        lines.insert(0, f'Showing the first 10 of {len(matches)} matching events.')
    return answer('activity', ' '.join(lines), matches[:10])


def ask(question: str, events: list[dict], alerts: list[dict],
        start: datetime | None = None, end: datetime | None = None) -> dict:
    text = ' '.join(question.casefold().split()).rstrip('?.!')
    activity_match = ACTIVITY.fullmatch(text)
    if (start or end) and not activity_match:
        return answer('unsupported', 'Time filters are supported for activity questions only.', [])
    if not events:
        return answer('empty', 'Process a frame to begin investigating this run.', [])
    if text in SUMMARY:
        result = summary(events, alerts)
        return answer('summary', result['summary'], result['evidence'])
    if text in SEEN or text in PRESENT:
        return objects(events, current=text in PRESENT)
    for pattern in VISITS:
        match = pattern.fullmatch(text)
        if match:
            return visits(match.group(1), events)
    alert_match = ALERT_QUESTION.fullmatch(text)
    if alert_match:
        return alert_answer(alerts, ALERT_RULES.get(alert_match.group(1)), 'are active' in text)
    if activity_match:
        location = activity_match.group(1)
        if location and location not in PLACES:
            return answer('unsupported', 'Supported site zones are ' + ', '.join(PLACES.values()) + '.', [])
        return activity(events, PLACES.get(location), start, end)
    return answer('unsupported', HELP, [])
