import asyncio
from datetime import datetime, timedelta

import pytest

from app import context, policy
from app.context import FrameAnalysis
from app.storage import Storage
from tests.test_gate1 import create_run, new_frame, open_api, search, step

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return 'asyncio'


@pytest.fixture
async def api(tmp_path):
    async with open_api(tmp_path) as client:
        yield client


async def get(api, path, endpoint, **params):
    response = await api.get(f'{path}/{endpoint}', params=params)
    assert response.status_code == 200, response.text
    return response.json()


async def ask(api, path, question, **filters):
    response = await api.post(f'{path}/ask', json={'question': question, **filters})
    assert response.status_code == 200, response.text
    return response.json()


def ids(result):
    return [ref['frame_id'] for ref in result['evidence']]


async def append(api, path, cursor, caption, seconds, battery=80, start='2026-12-28T23:59:40+05:30'):
    instant = datetime.fromisoformat(start) + timedelta(seconds=seconds)
    body = new_frame(expected_cursor=cursor, caption=caption, timestamp=instant.isoformat())
    body['telemetry']['battery_pct'] = battery
    response = await api.post(f'{path}/frames', json=body)
    assert response.status_code == 201, response.text
    return response.json()


async def test_no_future_results_and_independent_runs(api):
    first = await create_run(api, 'night_gate')
    second = await create_run(api, 'night_gate')
    for cursor in range(6):
        await step(api, first, cursor)
    assert (await get(api, first, 'alerts'))['total'] == 1
    state = await get(api, second, 'state')
    assert state['cursor'] == state['alert_count'] == 0
    assert state['latest_events'] == state['tracks'] == state['active_alerts'] == []
    for endpoint in ('alerts', 'events', 'frames'):
        assert (await get(api, second, endpoint))['total'] == 0
    assert (await get(api, second, 'summary'))['evidence'] == []
    assert (await ask(api, second, 'Which objects are present?'))['intent'] == 'empty'
    await step(api, second, 0)
    seen = await ask(api, second, 'What objects appeared?')
    assert ids(seen) == [1] and 'P-301' in seen['answer'] and 'P-302' not in seen['answer']
    assert ids(await get(api, second, 'summary')) == [1]
    assert (await ask(api, second, 'Why did gate alert trigger?'))['evidence'] == []


async def test_distinct_entries_context_log_summary_and_questions(api):
    path = await create_run(api)
    first = await step(api, path, 0)
    entry, = first['events']
    assert entry['kind'] == 'entry' and 'V-101' in entry['message'] and entry['zone'] == 'Main Gate'
    assert ids(entry) == [1] and entry['timestamp'] == first['frame']['timestamp']
    await step(api, path, 1)
    await step(api, path, 2)
    tracks = (await get(api, path, 'state'))['tracks']
    assert tracks[0]['visit_count'] == 1 and tracks[0]['last_zone'] == 'Garage'
    assert tracks[0]['first_seen']['frame_id'] == 1 and tracks[0]['last_seen']['frame_id'] == 3
    assert tracks[1]['track_id'] == 'P-201'
    present = await ask(api, path, 'Which objects are present?')
    assert ids(present) == [3] and 'V-101' in present['answer'] and 'P-201' in present['answer']
    assert ids(await ask(api, path, 'How many visits for V-101?')) == [1]
    for cursor in range(3, 12):
        result = await step(api, path, cursor)
        assert result['new_alerts'] == []
    assert (await get(api, path, 'alerts'))['total'] == 0
    state = await get(api, path, 'state')
    vehicles = {track['track_id']: track for track in state['tracks'] if track['object_type'] == 'truck'}
    assert [entry['frame_id'] for entry in vehicles['V-101']['entries']] == [1, 8]
    assert [entry['frame_id'] for entry in vehicles['V-102']['entries']] == [6]
    assert not any(track['observed_now'] for track in state['tracks'])
    events = (await get(api, path, 'events'))['items']
    repeat, = [event for event in events if event['kind'] == 'repeat_visit']
    assert repeat['severity'] == 'INFO' and repeat['frame_id'] == 8 and ids(repeat) == [1, 4, 8]
    assert (await get(api, path, 'events', limit=2, offset=3))['items'] == events[3:5]
    visits = await ask(api, path, 'How many distinct visits for v-101?')
    assert ids(visits) == [1, 4, 8] and '2 distinct visits' in visits['answer']
    assert ids(await ask(api, path, 'How many visits for V-102?')) == [6]
    assert ids(await ask(api, path, 'How many visits for V-999?')) == []
    assert 'No supported' in (await ask(api, path, 'Which objects are present?'))['answer']
    summary = await get(api, path, 'summary')
    assert ids(summary) == list(range(1, 13))
    assert '3 explicit vehicle entries' in summary['summary'] and '0 alerts' in summary['summary']
    assert summary['summary'].count('.') == 1
    assert (await ask(api, path, 'Summary'))['answer'] == summary['summary']
    unsupported = await ask(api, path, 'Who owns the blue truck?')
    assert not unsupported['supported'] and unsupported['evidence'] == []


async def test_midnight_trigger_dedup_resolution_and_citations(api):
    path = await create_run(api, 'night_gate')
    for cursor in range(5):
        assert (await step(api, path, cursor))['new_alerts'] == []
    before = await get(api, path, 'state')
    assert before['presence'][0]['duration_seconds'] == 15 and before['alert_count'] == 0
    assert '0 alerts' in (await get(api, path, 'summary'))['summary']
    attempts = await asyncio.gather(*(step(api, path, 5) for _ in range(4)))
    assert sum(not attempt['replayed'] for attempt in attempts) == 1
    opened, = attempts[0]['new_alerts']
    assert all(attempt['new_alerts'] == [opened] for attempt in attempts)
    assert opened['severity'] == 'WARNING' and opened['rule_id'] == 'R1'
    assert opened['started_at'] == '2026-12-28T23:59:45+05:30'
    assert opened['triggered_at'] == '2026-12-29T00:00:15+05:30'
    assert ids(opened) == [4, 5, 6] and opened['zone'] == 'Main Gate'
    assert opened['track_id'] == 'P-302' and '30 seconds' in opened['reason']
    assert 'verify' in opened['recommendation']
    assert (await get(api, path, 'state'))['active_alerts'] == [opened]
    why = await ask(api, path, 'Why did the gate alert trigger?')
    assert ids(why) == [4, 5, 6] and '30 seconds' in why['answer'] and 'P-302' in why['answer']
    assert (await step(api, path, 6))['new_alerts'] == []
    closed, = (await step(api, path, 7))['resolved_alerts']
    assert closed['resolution']['frame_id'] == 8 and closed['status'] == 'resolved'
    assert (await step(api, path, 8))['new_alerts'] == []
    assert (await get(api, path, 'alerts'))['items'] == [closed]
    assert (await get(api, path, 'state'))['active_alerts'] == []
    stale = await step(api, path, 5)
    assert stale['replayed'] and stale['new_alerts'] == [opened]
    assert (await get(api, path, 'alerts'))['items'] == [closed]
    logs = (await get(api, path, 'events'))['items']
    assert sum(event['kind'] == 'alert_opened' for event in logs) == 1
    frames = (await search(api, path))['items']
    for record in [*logs, closed]:
        for ref in record['evidence']:
            assert ref['timestamp'] == frames[ref['frame_id'] - 1]['timestamp']
    assert ids(await ask(api, path, 'What happened at Main Gate?',
                         start='2026-12-28T18:29:45Z', end='2026-12-29T00:00:15+05:30')) == [4, 5, 6]
    assert ids(await ask(api, path, 'What happened in Parking?')) == []
    assert '1 alert (0 active)' in (await get(api, path, 'summary'))['summary']


async def test_safety_independent_episodes_and_recovery(api):
    path = await create_run(api, 'safety')
    assert (await step(api, path, 0))['new_alerts'] == []
    smoke, = (await step(api, path, 1))['new_alerts']
    assert smoke['rule_id'] == 'R4' and smoke['severity'] == 'HIGH' and ids(smoke) == [2]
    assert 'verify' in smoke['recommendation'].lower() and smoke['zone'] == 'Loading Bay'
    battery, = (await step(api, path, 2))['new_alerts']
    assert battery['rule_id'] == 'R3' and battery['severity'] == 'WARNING' and ids(battery) == [3]
    assert '20%' in battery['reason'] and 'operator' in battery['recommendation']
    assert '20%' in (await ask(api, path, 'Why did the battery alert trigger?'))['answer']
    assert (await step(api, path, 3))['new_alerts'] == []
    assert (await get(api, path, 'state'))['active_alerts'] == [smoke, battery]
    fifth = await step(api, path, 4)
    assert ids(fifth['resolved_alerts'][0]) == [2, 5]
    assert (await step(api, path, 5))['resolved_alerts'] == []
    assert (await get(api, path, 'state'))['active_alerts'] == [battery]
    seventh = await step(api, path, 6)
    assert ids(seventh['resolved_alerts'][0]) == [3, 7]
    assert seventh['resolved_alerts'][0]['resolution']['zone'] == 'Garage'
    assert ids(await ask(api, path, 'What happened in Garage?')) == [7]
    assert (await get(api, path, 'state'))['active_alerts'] == []
    alerts = (await get(api, path, 'alerts'))['items']
    assert [(alert['rule_id'], alert['status']) for alert in alerts] == [('R4', 'resolved'), ('R3', 'resolved')]
    assert ids(await ask(api, path, 'What alerts were raised?')) == [2, 3, 5, 7]
    assert ids(await ask(api, path, 'What alerts were raised and why?')) == [2, 3, 5, 7]


@pytest.mark.parametrize('break_caption,gap', [
    ('A person [Q-9] stands near Main Gate.', 20.001),
    ('A person [Q-9] exits Main Gate.', 15),
    ('A person [Q-9] stands at Garage.', 15),
    ('A person [Q-9] is visible.', 15),
    ('No people visible.', 15),
    ('Maybe a person [Q-9] is standing at Main Gate.', 15),
    ('A person [Q-10] stands at Main Gate.', 15),
    ('A person stands at Main Gate.', 15),
])
async def test_break_in_continuity_requires_new_full_window(api, break_caption, gap):
    path = await create_run(api, 'custom')
    caption = 'A pedestrian [Q-9] walks near Main Gate.'
    expected = [3, 4, 5] if gap > 20 else [4, 5, 6]
    for cursor, seconds in enumerate([0, 10, 10 + gap, 45, 65, 75]):
        result = await append(api, path, cursor, break_caption if cursor == 2 else caption, seconds)
        assert bool(result['new_alerts']) == (cursor + 1 == expected[-1])
    alert, = (await get(api, path, 'alerts'))['items']
    assert ids(alert) == expected


async def test_property_clock_converts_offsets_and_observes_boundaries(api):
    path = await create_run(api, 'custom')
    caption = 'A person [Clock] stands at Main Gate.'
    for cursor, seconds in enumerate([0, 15, 30, 45]):
        result = await append(api, path, cursor, caption, seconds, start='2026-12-28T16:29:45Z')
        assert bool(result['new_alerts']) == (cursor == 3)
    assert ids(result['new_alerts'][0]) == [2, 3, 4]
    for cursor, seconds in enumerate([0, 15, 30, 45], 4):
        result = await append(api, path, cursor, caption, seconds, start='2026-12-29T00:29:15Z')
        assert bool(result['new_alerts']) == (cursor == 6)
        assert bool(result['resolved_alerts']) == (cursor in (4, 7))
    assert (await get(api, path, 'state'))['presence'] == []


async def test_same_label_changing_restricted_zone_restarts_window(api, monkeypatch):
    monkeypatch.setattr(context, 'RESTRICTED_ZONES', policy.RESTRICTED_ZONES | {'Garage'})
    path = await create_run(api, 'custom')
    for cursor, zone in enumerate(['Main Gate', 'Main Gate', 'Garage', 'Garage', 'Garage']):
        result = await append(api, path, cursor, f'Person [D3] stands at {zone}.', cursor * 15)
        assert bool(result['new_alerts']) == (cursor == 4)
    assert ids(result['new_alerts'][0]) == [3, 4, 5]


async def test_independent_person_windows_and_subsecond_duration(api):
    path = await create_run(api, 'custom')
    people = 'A person [A] stands at Main Gate and person [B] walks at Main Gate.'
    for cursor, seconds in enumerate([0, 15, 29.999999, 30]):
        result = await append(api, path, cursor, people, seconds)
        assert len(result['new_alerts']) == (2 if cursor == 3 else 0)
    assert {item['track_id'] for item in result['new_alerts']} == {'A', 'B'}
    result = await append(api, path, 4, 'A person [B] stands at Main Gate.', 40)
    assert [item['track_id'] for item in result['resolved_alerts']] == ['A']
    assert [item['track_id'] for item in (await get(api, path, 'state'))['active_alerts']] == ['B']


async def test_dynamic_visit_transitions_and_ambiguous_labels(api):
    path = await create_run(api, 'custom')
    captions = [
        'A green delivery truck [Z-915] enters at Parking.',
        'A green delivery truck [Z-915] enters at Parking.',
        'A green delivery truck [Z-916] enters at Parking.',
        'A green delivery truck exits Parking.',
        'A green delivery truck [Z-915] enters at Parking.',
        'A green delivery truck [Z-915] exits Parking.',
        'A green delivery truck [Z-915] enters at Parking.',
        'A truck [Z-915] exits Parking. A truck [Z-915] enters at Garage.',
        'A person [Z-915] stands at Main Gate.',
    ]
    for cursor, caption in enumerate(captions):
        result = await append(api, path, cursor, caption, cursor * 10)
        assert result['new_alerts'] == []
    logs = (await get(api, path, 'events'))['items']
    assert [ids(e) for e in logs if e['kind'] == 'repeat_visit'] == [[1, 6, 7]]
    assert len([e for e in logs if e['kind'] == 'ambiguous']) == 3
    tracks = (await get(api, path, 'state'))['tracks']
    assert [(t['track_id'], t['visit_count']) for t in tracks] == [('Z-915', 2), ('Z-916', 1)]
    assert (await search(api, path, object='green'))['total'] == 7


async def test_generic_vehicle_reference_can_close_a_labeled_truck_visit(api):
    path = await create_run(api, 'custom')
    for cursor, phrase in enumerate(['Vehicle [F9] enters', 'Truck [F9] parks', 'Vehicle [F9] exits',
                                     'A truck [F9] enters']):
        result = await append(api, path, cursor, phrase + ' at Parking.', cursor * 10)
    event, = result['events']
    assert event['kind'] == 'repeat_visit' and ids(event) == [1, 3, 4]
    assert ids(await ask(api, path, 'How many visits did vehicle F9 make?')) == [1, 3, 4]


async def test_battery_hysteresis_and_zone_specific_smoke_retrigger(api):
    path = await create_run(api, 'custom')
    captions = [
        'No smoke visible at Garage.', 'Smoke near Garage. Smoke is rising at Parking.',
        'Smoke remains visible at Parking.', 'Smoke has cleared at Parking.', 'Smoke is visible at Parking.',
    ]
    for cursor, battery in enumerate([20, 25, 25.1, 20, 19]):
        result = await append(api, path, cursor, captions[cursor], cursor * 10, battery)
        expected = [['R3'], ['R4', 'R4'], [], ['R3'], ['R4']]
        assert [alert['rule_id'] for alert in result['new_alerts']] == expected[cursor]
    items = (await get(api, path, 'alerts'))['items']
    assert [ids(a) for a in items] == [[1, 3], [2, 3], [2, 4], [4], [5]]


async def test_mixed_caption_and_custom_alert_retry(api):
    path = await create_run(api, 'custom')
    caption = 'A truck [T-33] enters Garage and smoke is billowing at Loading Bay.'
    first = await append(api, path, 0, caption, 0, 18)
    assert [a['rule_id'] for a in first['new_alerts']] == ['R4', 'R3']
    again = await append(api, path, 0, caption, 0, 18)
    assert again['replayed'] and again['new_alerts'] == first['new_alerts']
    assert (await get(api, path, 'alerts'))['total'] == 2
    assert [event['kind'] for event in first['events']] == ['entry', 'observation', 'alert_opened', 'alert_opened']
    assert (await get(api, path, 'events'))['items'] == first['events']
    result = await append(api, path, 1, 'No smoke visible at Loading Bay and a car is parked near Garage.', 10, 22)
    assert result['resolved_alerts'][0]['rule_id'] == 'R4'
    assert [o['object_type'] for o in result['frame']['observations']] == ['car']
    assert (await get(api, path, 'state'))['alert_count'] == 2


@pytest.mark.parametrize('caption', [
    'No truck visible at Gate.', 'Maybe smoke near Garage.', 'Smoke detector at Garage.',
    'Smoke is not visible near Garage.', 'Is smoke visible at Garage?', 'Potential smoke at Parking.',
    'Smoke is visible.', 'No known activity.', 'A person stands at Main Gate.',
    'Something resembling smoke at Garage.', 'A sign reads smoke at Loading Bay.',
])
async def test_unknown_or_unlabeled_evidence_stays_cautious(api, caption):
    path = await create_run(api, 'custom')
    for cursor, seconds in enumerate([0, 15, 30]):
        result = await append(api, path, cursor, caption, seconds)
        assert result['new_alerts'] == []
        assert result['frame']['caption'] == caption
        assert all(obs['track_id'] is None for obs in result['frame']['observations'])
    assert (await get(api, path, 'state'))['tracks'] == []
    assert (await search(api, path))['total'] == 3


async def test_validation_and_transaction_failure_leave_context_unchanged(api, monkeypatch):
    path = await create_run(api, 'safety')
    await step(api, path, 0)
    before = await get(api, path, 'state')
    invalid = await api.post(f'{path}/ask', json={
        'question': 'What happened?', 'start': '2026-12-29T00:00:00Z', 'end': '2026-12-28T00:00:00Z',
    })
    assert invalid.status_code == 422
    for question in (' ', 'x' * 301):
        assert (await api.post(f'{path}/ask', json={'question': question})).status_code == 422

    def fail_analysis(self):
        raise RuntimeError('Simulated analysis failure')

    with monkeypatch.context() as fault:
        fault.setattr(FrameAnalysis, 'apply', fail_analysis)
        with pytest.raises(RuntimeError, match='Simulated analysis failure'):
            await step(api, path, 1)
    assert (await get(api, path, 'state')) == before
    assert (await search(api, path))['total'] == 1
    assert (await get(api, path, 'alerts'))['total'] == 0
    assert len((await step(api, path, 1))['new_alerts']) == 1


@pytest.mark.parametrize('legacy', [False, True])
async def test_reopen_and_migrate_processed_evidence_only(tmp_path, legacy):
    async with open_api(tmp_path) as client:
        path = await create_run(client, 'night_gate')
        for cursor in range(6):
            await step(client, path, cursor)
        before = await get(client, path, 'state')
    if legacy:
        # A temporary Gate 1 database has only the run, frame and observation tables.
        with Storage(tmp_path / 'drone_security.sqlite3').connect(write=True) as connection:
            connection.execute('DROP TABLE frame_analysis')
            connection.execute('DROP TABLE run_context')
    async with open_api(tmp_path) as client:
        assert (await get(client, path, 'state')) == before
        assert ids(await get(client, path, 'summary')) == list(range(1, 7))
        assert (await step(client, path, 5))['replayed']
        assert (await step(client, path, 6))['new_alerts'] == []
        assert len((await step(client, path, 7))['resolved_alerts']) == 1
    async with open_api(tmp_path) as client:
        assert (await get(client, path, 'alerts'))['total'] == 1
        assert (await get(client, path, 'state'))['active_alerts'] == []
