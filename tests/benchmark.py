"""Run with python -m tests.benchmark. Only scoring reads the reference labels."""
import json
import platform
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from app.agent import process_next_frame
from app.extractor import extract_observations
from app.models import FixtureFrame, Scenario
from app.policy import LOW_BATTERY, RESTRICTED_ZONES, after_hours
from app.scenarios import load_scenarios
from app.storage import Storage, get_memory

HERE = Path(__file__).resolve().parent


def stateless(frame: FixtureFrame, property_timezone: str) -> tuple[list[dict], list[str]]:
    """Emit immediately for each local cue, with no previous-frame input."""
    alerts = []
    sightings = []

    def emit(rule, zone, track=None):
        source = {'frame_id': frame.sequence, 'timestamp': frame.timestamp.isoformat()}
        alerts.append({'rule_id': rule, 'zone': zone, 'track_id': track,
                       'frame_id': frame.sequence, 'evidence': [source]})

    for obs in extract_observations(frame.caption):
        if obs.object_type == 'truck' and obs.track_id:
            sightings.append(obs.track_id)
        if (obs.object_type == 'person' and obs.action != 'exit' and obs.object_zone in RESTRICTED_ZONES
                and after_hours(frame.timestamp, property_timezone)):
            emit('R1', obs.object_zone, obs.track_id)
        if obs.object_type == 'smoke' and obs.action != 'cleared' and obs.object_zone:
            emit('R4', obs.object_zone)
    if frame.telemetry.battery_pct <= LOW_BATTERY:
        emit('R3', frame.telemetry.drone_zone)
    return alerts, sightings


def evaluate(scenario: Scenario, storage: Storage, scenarios: dict[str, Scenario], *, samples=None):
    run = storage.create_run(scenario)
    baseline, contextual = [], []
    sightings = Counter()
    elapsed = 0.0
    for frame in scenario.frames:
        cue_start = perf_counter()
        alerts, trucks = stateless(frame, scenario.property_timezone)
        cue_elapsed = perf_counter() - cue_start
        baseline.extend(alerts)
        sightings.update(trucks)
        started = perf_counter()
        result = process_next_frame(storage, scenarios, run['run_id'], frame.sequence - 1)
        duration = perf_counter() - started
        elapsed += duration
        if samples is not None:
            samples['stateless'].append(cue_elapsed)
            samples['contextual'].append(duration)
        stored = result['frame']
        assert stored['sequence'] == frame.sequence and stored['caption'] == frame.caption
        assert stored['timestamp'] == frame.timestamp.isoformat()
        assert stored['telemetry'] == frame.telemetry.model_dump(exclude_none=True)
        contextual.extend(result['new_alerts'])
    with storage.connect() as connection:
        memory = get_memory(connection, run['run_id'])
    visits = {key: len(track.entries) for key, track in memory.tracks.items() if track.object_type == 'truck'}
    return baseline, contextual, sightings, visits, elapsed


def score(alerts: list[dict], episodes: list[dict], frames: list[FixtureFrame]) -> Counter:
    emitted = Counter(emitted=len(alerts), episodes=len(episodes))
    times = {frame.sequence: frame.timestamp.isoformat() for frame in frames}
    matched = set()
    for alert in alerts:
        sequence = alert['frame_id']
        refs = alert['evidence']
        if (any(ref['frame_id'] == sequence for ref in refs)
                and all(ref['frame_id'] <= sequence and times.get(ref['frame_id']) == ref['timestamp'] for ref in refs)):
            emitted['cited'] += 1
        for index, episode in enumerate(episodes):
            if (alert['rule_id'] != episode['rule'] or alert['track_id'] != episode['track']
                    or alert['zone'] != episode['zone'] or not episode['first'] <= sequence <= episode['last']):
                continue
            if sequence < episode['trigger']:
                emitted['early'] += 1
            elif index in matched:
                emitted['duplicate'] += 1
            else:
                matched.add(index)
                emitted['late' if sequence > episode['trigger'] else 'on_time'] += 1
            break
        else:
            emitted['false'] += 1
    emitted['missed'] = len(episodes) - len(matched)
    return emitted


def report(name: str, counts: Counter) -> None:
    columns = ('episodes', 'emitted', 'on_time', 'early', 'duplicate', 'false', 'late', 'missed', 'cited')
    print(name, ' '.join(f'{key}={counts[key]}' for key in columns))


def main() -> None:
    scenarios = load_scenarios(HERE.parent / 'scenarios')
    labels = json.loads((HERE / 'benchmark_labels.json').read_text(encoding='utf-8'))
    if set(labels) != {name for name, scenario in scenarios.items() if scenario.frames}:
        raise ValueError('Each input fixture requires independent evaluation labels.')
    print(platform.system(), platform.machine(), 'Python', platform.python_version())
    total_frames, total_seconds = 0, 0.0
    totals = {'stateless': Counter(), 'contextual': Counter()}
    with TemporaryDirectory() as directory:
        storage = Storage(Path(directory) / 'benchmark.sqlite3')
        storage.initialize()
        for name, expected in labels.items():
            scenario = scenarios[name]
            baseline, contextual, sightings, visits, elapsed = evaluate(scenario, storage, scenarios)
            total_frames += len(scenario.frames)
            total_seconds += elapsed
            print(name, 'frames', len(scenario.frames))
            for method, predictions in [('stateless', baseline), ('contextual', contextual)]:
                counts = score(predictions, expected['episodes'], scenario.frames)
                report(method, counts)
                totals[method].update(counts)
                print('  triggers', [(a['rule_id'], a['frame_id']) for a in predictions])
                for label in expected.get('brief_tracks', []):
                    print('  brief', label, 'alerts', sum(a['track_id'] == label for a in predictions))
            for label, count in expected.get('truck_visits', {}).items():
                print(f'  {label} expected={count} stateless={sightings[label]} contextual={visits.get(label, 0)}')
    for method, counts in totals.items():
        report('overall ' + method, counts)
    print(f'Contextual ingest including SQLite: {total_frames} frames, {total_seconds * 1000:.2f} ms total, '
          f'{total_seconds * 1000 / total_frames:.2f} ms/frame')


if __name__ == '__main__':
    main()
