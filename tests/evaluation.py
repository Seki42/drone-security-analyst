"""Offline comparison. Run python -m tests.evaluation [--write] from the project root."""
import argparse
import json
import platform
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from math import ceil
from pathlib import Path
from statistics import fmean, median
from tempfile import TemporaryDirectory

from app.scenarios import load_scenarios
from app.storage import Storage
from tests.benchmark import evaluate, score

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATASETS = {
    'original': (ROOT / 'scenarios', HERE / 'benchmark_labels.json'),
    'holdout': (HERE / 'holdout/scenarios', HERE / 'holdout/expected.json'),
}
METHODS = ('stateless', 'contextual')
PASSES = 5
COLUMNS = ('episodes', 'emitted', 'on_time', 'late', 'early', 'duplicate', 'false', 'missed',
           'cited', 'visit_tracks', 'correct_visits')


def fingerprint(folder, labels):
    """Stable across Windows and Linux line endings."""
    digest = sha256()
    for path in [labels, *sorted(folder.glob('*.json'))]:
        digest.update(path.name.encode())
        digest.update(path.read_text(encoding='utf-8').encode())
    return digest.hexdigest()


def measured_latency(seconds):
    ordered = sorted(value * 1000 for value in seconds)
    return {
        'samples': len(ordered),
        'mean_ms': round(fmean(ordered), 4),
        'median_ms': round(median(ordered), 4),
        'p95_ms': round(ordered[ceil(.95 * len(ordered)) - 1], 4),
    }


def replay(scenarios, labels, database, samples):
    storage = Storage(database)
    storage.initialize()
    totals = {method: Counter() for method in METHODS}
    breakdown = {}
    for name, expected in labels.items():
        scenario = scenarios[name]
        base, context, sightings, visits, _ = evaluate(scenario, storage, scenarios, samples=samples)
        case = {'frames': len(scenario.frames), 'expected_visits': expected.get('truck_visits', {})}
        for method, alerts, tracks in (('stateless', base, sightings), ('contextual', context, visits)):
            counts = score(alerts, expected['episodes'], scenario.frames)
            observed = {label: tracks.get(label, 0) for label in case['expected_visits']}
            counts['visit_tracks'] = len(observed)
            counts['correct_visits'] = sum(actual == case['expected_visits'][label]
                                            for label, actual in observed.items())
            totals[method].update(counts)
            case[method] = {
                'counts': {key: counts[key] for key in COLUMNS},
                'visits': observed,
                'triggers': [[a['rule_id'], a['zone'], a['track_id'], a['frame_id']] for a in alerts],
            }
        breakdown[name] = case
    return {m: {key: totals[m][key] for key in COLUMNS} for m in METHODS}, breakdown


def measure(folder, label_path, passes=PASSES):
    scenarios = load_scenarios(folder)
    labels = json.loads(label_path.read_text(encoding='utf-8'))
    if set(labels) != {key for key, item in scenarios.items() if item.frames}:
        raise ValueError('Missing or extra scenario labels')
    for name, expected in labels.items():
        for episode in expected['episodes']:
            if not 1 <= episode['first'] <= episode['trigger'] <= episode['last'] <= len(scenarios[name].frames):
                raise ValueError(f'Invalid reference interval for {name}')
    frames = sum(len(scenarios[name].frames) for name in labels)
    samples = {m: [] for m in METHODS}
    with TemporaryDirectory() as tmp:
        for index in range(passes):
            measured = replay(scenarios, labels, Path(tmp) / f'pass-{index}.sqlite3', samples)
            if index and measured != previous:
                raise ValueError('Outputs varied between repeated passes')
            previous = measured
    totals, breakdown = measured
    result = {'scenarios': len(labels), 'frames': frames, 'fingerprint': fingerprint(folder, label_path)}
    for method in METHODS:
        if len(samples[method]) != frames * passes:
            raise ValueError('Incomplete timing data')
        result[method] = {**totals[method], **measured_latency(samples[method])}
    return result, breakdown


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='Publish aggregate measurements to the local static folder')
    args = parser.parse_args()
    snapshot = {
        'measured_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'environment': f'{platform.system()} {platform.machine()} / Python {platform.python_version()}',
        'passes': PASSES,
    }
    for name, paths in DATASETS.items():
        results, cases = measure(*paths)
        snapshot[name] = results
        for key, case in cases.items():
            print(name, key, json.dumps(case))
    print(json.dumps(snapshot, indent=2))
    if args.write:
        destination = ROOT / 'app/static/evaluation.json'
        destination.write_text(json.dumps(snapshot, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
