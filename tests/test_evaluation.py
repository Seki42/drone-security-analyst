"""Regression checks for the offline report. No model or hosted service access."""
import json

import pytest

from app.scenarios import load_scenarios
from tests.benchmark import score
from tests.evaluation import COLUMNS, DATASETS, METHODS, PASSES, ROOT, measure, measured_latency
from tests.test_gate1 import open_api

SNAPSHOT = ROOT / 'app/static/evaluation.json'


@pytest.mark.parametrize('name', DATASETS)
def test_saved_counts_match_replay_and_dataset(name):
    saved = json.loads(SNAPSHOT.read_text(encoding='utf-8'))
    actual, cases = measure(*DATASETS[name], passes=1)
    dataset = saved[name]
    assert saved['passes'] == PASSES
    assert dataset['fingerprint'] == actual['fingerprint']
    assert dataset['scenarios'] == len(cases)
    assert dataset['frames'] == sum(case['frames'] for case in cases.values())
    for method in METHODS:
        totals = dataset[method]
        assert totals['samples'] == dataset['frames'] * saved['passes']
        assert 0 <= totals['median_ms'] <= totals['p95_ms'] and totals['mean_ms'] > 0
        for key in COLUMNS:
            assert totals[key] == actual[method][key]
        assert totals['emitted'] == sum(totals[k] for k in ('on_time','late','early','duplicate','false'))
        assert totals['episodes'] == totals['on_time'] + totals['late'] + totals['missed']
        expected_pairs = [(count, row[method]['visits'][label]) for row in cases.values()
                          for label, count in row['expected_visits'].items()]
        assert totals['visit_tracks'] == len(expected_pairs)
        assert totals['correct_visits'] == sum(a == b for a, b in expected_pairs)


def test_scorer_separates_late_duplicate_and_invalid_references():
    frames = load_scenarios(DATASETS['holdout'][0])['broken_watch'].frames

    def emit(seq, other=None):
        refs = [{'frame_id': n, 'timestamp': frames[n-1].timestamp.isoformat()}
                for n in ([seq] if other is None else [seq, other])]
        return {'frame_id': seq, 'rule_id': 'R1', 'zone': 'Main Gate', 'track_id': 'X', 'evidence': refs}

    first = dict(rule='R1', zone='Main Gate', track='X', first=2, trigger=4, last=8)
    second = dict(first, track='Y')
    alerts = [emit(1), emit(2,4), emit(5), emit(6)]
    alerts[-1]['evidence'][0]['timestamp'] = frames[0].timestamp.isoformat()
    result = score(alerts, [first, second], frames)
    assert result['false'] == result['early'] == result['late'] == result['duplicate'] == result['missed'] == 1
    assert result['on_time'] == 0 and result['cited'] == 2


def test_latency_units_and_nearest_rank():
    assert measured_latency([n / 1000 for n in range(1,21)]) == {
        'samples': 20, 'mean_ms': 10.5, 'median_ms': 10.5, 'p95_ms': 19,
    }


def test_static_report_is_separate_from_operational_scenarios(tmp_path):
    import asyncio

    async def check():
        async with open_api(tmp_path) as api:
            result = await api.get('/static/evaluation.json')
            assert result.status_code == 200 and result.json() == json.loads(SNAPSHOT.read_text())
            assert set(result.json()) == {'original','holdout','environment','measured_at','passes'}
            live = (await api.get('/api/scenarios')).json()
            assert {item['scenario_id'] for item in live} == {'routine','night_gate','safety','custom'}
            assert (await api.get('/tests/holdout/expected.json')).status_code == 404
            assert (await api.get('/static/evaluation.js')).status_code == 200
    asyncio.run(check())
