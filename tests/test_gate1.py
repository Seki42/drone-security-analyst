import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

from app.extractor import extract_observations
from app.main import create_app
from app.models import MAX_BODY_BYTES, MAX_FRAMES, Scenario
from app.storage import Storage

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return 'asyncio'


@asynccontextmanager
async def open_api(data_dir):
    app = create_app(data_dir=data_dir)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url='http://test.local'
    ) as client:
        yield client


@pytest.fixture
async def api(tmp_path):
    async with open_api(tmp_path) as client:
        yield client


async def create_run(api, scenario='routine'):
    response = await api.post('/api/runs', json={'scenario_id': scenario})
    assert response.status_code == 201, response.text
    run = response.json()
    assert run['cursor'] == 0
    return f"/api/runs/{run['run_id']}"


async def step(api, path, cursor):
    response = await api.post(f'{path}/step', json={'expected_cursor': cursor})
    assert response.status_code == 200, response.text
    return response.json()


async def search(api, path, **filters):
    response = await api.get(f'{path}/frames', params=filters)
    assert response.status_code == 200, response.text
    return response.json()


def sequences(archive):
    return [frame['sequence'] for frame in archive['items']]


def new_frame(**overrides):
    return {
        'expected_cursor': 0,
        'timestamp': '2026-12-29T01:00:00+05:30',
        'caption': 'A green delivery lorry [ZX-915] arrived near Parking.',
        'telemetry': {'drone_zone': 'Garage', 'altitude_m': 17, 'speed_mps': 1.5, 'heading_deg': 90, 'battery_pct': 71},
        **overrides,
    }


async def test_health_and_smoke_page(api):
    health = await api.get('/health')
    assert health.status_code == 200
    assert health.json() == {'status': 'ok', 'mode': 'simulation'}
    page = await api.get('/')
    assert page.status_code == 200
    assert 'Synthetic caption and telemetry simulation' in page.text
    assert 'Process next frame' in page.text
    schema = await api.get('/openapi.json')
    assert '/api/runs/{run_id}/step' in schema.json()['paths']


async def test_run_isolation_and_no_future_evidence(api):
    catalog = await api.get('/api/scenarios')
    assert {s['scenario_id']: s['frame_count'] for s in catalog.json()} == {
        'night_gate': 9, 'routine': 12, 'safety': 7, 'custom': 0,
    }
    assert all('frames' not in scenario for scenario in catalog.json())
    first = await create_run(api)
    second = await create_run(api)
    assert first != second
    assert (await search(api, first))['total'] == 0
    assert (await api.get(f'{first}/state')).json()['latest_frame'] is None
    frame = (await step(api, first, 0))['frame']
    assert (await search(api, first))['items'] == [frame]
    assert (await search(api, second, object='truck'))['total'] == 0
    assert (await search(api, first, object='V-102'))['total'] == 0
    assert (await api.get(f'{first}/frames/2')).status_code == 404
    assert (await api.get(f'{second}/frames/1')).status_code == 404
    missing = await api.get(f"/api/runs/{'0' * 32}/state")
    assert missing.status_code == 404


async def test_frame_and_observation_keep_original_evidence(api):
    path = await create_run(api)
    first = (await step(api, path, 0))['frame']
    raw = json.loads((Path(__file__).parents[1] / 'scenarios' / 'routine.json').read_text(encoding='utf-8'))['frames'][0]
    assert first['sequence'] == first['frame_id'] == raw['sequence']
    assert first['caption'] == raw['caption']
    assert first['timestamp'] == raw['timestamp']
    assert first['telemetry'] == raw['telemetry']
    assert first['observations'] == [{
        'object_type': 'truck', 'descriptor': 'blue Ford F150 truck', 'track_id': 'V-101',
        'object_zone': 'Main Gate', 'action': 'enter', 'association': 'explicit', 'evidence': raw['caption'][:-1],
    }]
    await step(api, path, 1)
    third = (await step(api, path, 2))['frame']
    assert [(o['track_id'], o['action'], o['object_zone']) for o in third['observations']] == [
        ('V-101', 'parked', 'Garage'), ('P-201', 'walking', 'Parking'),
    ]
    assert (await api.get(f'{path}/frames/1')).json() == first


async def test_routine_archive_combines_literal_object_and_inclusive_time_filters(api):
    path = await create_run(api)
    for cursor in range(12):
        assert (await step(api, path, cursor))['cursor'] == cursor + 1
    done = await step(api, path, 12)
    assert done == {'cursor': 12, 'fixture_complete': True, 'frame': None, 'replayed': False}
    all_frames = await search(api, path)
    assert all_frames['total'] == 12
    assert all_frames['items'][4]['observations'] == []
    assert all_frames['items'][10]['observations'][0]['association'] == 'unknown'
    assert all_frames['items'][10]['observations'][0]['track_id'] is None
    assert sequences(await search(api, path, object='TrUcK')) == [1, 2, 3, 4, 6, 7, 8, 9, 10]
    assert sequences(await search(api, path, q='white car')) == [11]
    assert sequences(await search(api, path, object='FORD f150', object_type='truck', limit=2, offset=1)) == [2, 3]
    assert sequences(await search(api, path, object='v-101', object_type='truck',
                                  start='2026-12-28T06:31:10Z', end='2026-12-28T12:01:30+05:30')) == [8, 9, 10]
    assert sequences(await search(api, path, object_type='car', object='v-101')) == []
    assert sequences(await search(api, path, object_type='person', object='v-101')) == []
    for pattern in ('%', '_', "' OR 1=1 --"):
        assert (await search(api, path, object=pattern))['total'] == 0
        assert (await search(api, path, q=pattern))['total'] == 0
    assert (await search(api, path))['total'] == 12


async def test_night_archive_across_midnight(api):
    path = await create_run(api, 'night_gate')
    for cursor in range(9):
        await step(api, path, cursor)
    matches = await search(api, path, object='p-302', start='2026-12-28T23:59:45+05:30', end='2026-12-29T00:00:15+05:30')
    assert sequences(matches) == [4, 5, 6]
    assert (await api.get(f'{path}/frames/3')).json()['observations'] == []


async def test_safety_preserves_smoke_clearance_and_battery_as_evidence(api):
    path = await create_run(api, 'safety')
    for cursor in range(7):
        await step(api, path, cursor)
    archive = await search(api, path)
    assert archive['total'] == 7
    first, second, third, _, fifth, sixth, seventh = archive['items']
    assert [observation['object_type'] for observation in first['observations']] == ['car']
    assert second['observations'][0]['object_type'] == 'smoke'
    assert third['telemetry']['battery_pct'] == 20
    assert fifth['observations'][0]['action'] == 'cleared'
    assert sixth['observations'] == []
    assert seventh['telemetry']['battery_pct'] == 27


async def test_concurrent_step_retry_only_writes_once(api):
    path = await create_run(api)
    results = await asyncio.gather(*(step(api, path, 0) for _ in range(6)))
    assert sum(not result['replayed'] for result in results) == 1
    assert all(result['frame'] == results[0]['frame'] for result in results)
    assert (await search(api, path))['total'] == 1
    assert (await api.get(f'{path}/state')).json()['cursor'] == 1
    second = await step(api, path, 1)
    retry = await step(api, path, 0)
    assert retry['frame'] == results[0]['frame'] and retry['cursor'] == second['cursor'] == 2


async def test_custom_input_uses_same_pipeline_and_retries_are_idempotent(api):
    path = await create_run(api, 'custom')
    body = new_frame()
    first = await api.post(f'{path}/frames', json=body)
    assert first.status_code == 201, first.text
    frame = first.json()['frame']
    assert frame['caption'] == body['caption'] and frame['telemetry'] == body['telemetry']
    assert frame['source'] == 'custom'
    assert [(o['object_type'], o['track_id'], o['descriptor'], o['object_zone'], o['action'])
            for o in frame['observations']] == [('truck', 'ZX-915', 'green delivery lorry', 'Parking', 'enter')]
    repeat = await api.post(f'{path}/frames', json=body)
    assert repeat.status_code == 201 and repeat.json()['replayed'] and repeat.json()['frame'] == frame
    conflict = await api.post(f'{path}/frames', json={**body, 'caption': 'A car parks at Garage.'})
    assert conflict.status_code == 409
    for timestamp in ('2026-12-28T19:30:00Z', '2026-12-28T19:29:59Z'):
        out_of_order = await api.post(f'{path}/frames', json={**body, 'timestamp': timestamp, 'expected_cursor': 1})
        assert out_of_order.status_code == 409
    assert sequences(await search(api, path, object='zx-915')) == [1]


async def test_custom_append_must_follow_all_fixture_frames(api):
    path = await create_run(api, 'safety')
    assert (await api.post(f'{path}/frames', json=new_frame())).status_code == 409
    assert (await search(api, path))['total'] == 0
    for cursor in range(7):
        await step(api, path, cursor)
    post = await api.post(f'{path}/frames', json=new_frame(expected_cursor=7, caption='A white sedan is visible.'))
    assert post.status_code == 201
    observation = post.json()['frame']['observations'][0]
    assert observation['object_zone'] is None and observation['track_id'] is None
    assert sequences(await search(api, path, object='sedan')) == [8]
    stale_fixture_step = await api.post(f'{path}/step', json={'expected_cursor': 7})
    assert stale_fixture_step.status_code == 409
    assert (await step(api, path, 8))['frame'] is None


@pytest.mark.parametrize('changes', [
    {'timestamp': '2026-12-29T01:00:00'}, {'timestamp': '2026-12-29T01:00:00+05:60'},
    {'timestamp': 1_798_487_600}, {'caption': ' '}, {'caption': 'x' * 2_001},
    {'caption': 'A truck\x00 is parked.'},
    {'telemetry': {**new_frame()['telemetry'], 'battery_pct': 101}},
    {'telemetry': {**new_frame()['telemetry'], 'battery_pct': '80'}},
    {'telemetry': {**new_frame()['telemetry'], 'heading_deg': 360}},
    {'telemetry': {'battery_pct': 50}}, {'expected_cursor': True}, {'extra': 'invalid'},
])
async def test_invalid_frame_does_not_advance_run(api, changes):
    path = await create_run(api, 'custom')
    response = await api.post(f'{path}/frames', json=new_frame(**changes))
    assert response.status_code == 422, response.text
    assert (await api.get(f'{path}/state')).json()['cursor'] == 0
    assert (await search(api, path))['total'] == 0


async def test_invalid_filters_missing_scenario_and_large_request(api):
    path = await create_run(api, 'custom')
    assert (await api.post('/api/runs', json={'scenario_id': 'nonexistent'})).status_code == 404
    assert (await api.post('/api/runs', json={'scenario_id': '../../outside'})).status_code == 422
    assert (await api.get(f'{path}/frames', params={'start': 'yesterday'})).status_code == 422
    assert (await api.get(f'{path}/frames', params={
        'start': '2026-12-28T12:05:00+05:30', 'end': '2026-12-28T06:30:00Z',
    })).status_code == 422
    assert (await api.get(f'{path}/frames', params={'limit': 101})).status_code == 422
    oversized = await api.post(f'{path}/frames', content=b'x' * (MAX_BODY_BYTES + 1))
    assert oversized.status_code == 413
    ahead = await api.post(f'{path}/step', json={'expected_cursor': MAX_FRAMES})
    assert ahead.status_code == 409
    assert (await search(api, path))['total'] == 0


async def test_database_reopens_and_resumes_at_persisted_cursor(tmp_path):
    async with open_api(tmp_path) as api:
        path = await create_run(api)
        before = await step(api, path, 0)
    with Storage(tmp_path / 'drone_security.sqlite3').connect() as connection:
        assert connection.execute('SELECT count(*) FROM observations').fetchone()[0] == 1
    async with open_api(tmp_path) as api:
        assert (await search(api, path))['items'] == [before['frame']]
        assert (await api.get(f'{path}/state')).json()['cursor'] == 1
        retry = await step(api, path, 0)
        assert retry['replayed'] and retry['frame'] == before['frame']
        assert (await step(api, path, 1))['frame']['sequence'] == 2
        assert sequences(await search(api, path)) == [1, 2]


async def test_startup_rejects_out_of_order_and_missing_fixtures(tmp_path):
    directory = tmp_path / 'scenarios'
    directory.mkdir()
    app = create_app(data_dir=tmp_path / 'data', scenario_dir=directory)
    with pytest.raises(ValueError, match='No synthetic scenario'):
        async with app.router.lifespan_context(app):
            pytest.fail('Startup should reject missing fixtures')
    scenario = dict(scenario_id='test', title='Synthetic test', description='Synthetic input',
                    property_timezone='Asia/Kolkata', source='original_synthetic_text_frames')
    earlier = new_frame(timestamp='2026-12-29T00:59:00+05:30')
    later = new_frame()
    for frame in (later, earlier):
        del frame['expected_cursor']
    for frames in [[dict(later, sequence=1), dict(earlier, sequence=2)], [dict(later, sequence=2)]]:
        with pytest.raises(ValueError, match='consecutive sequences'):
            Scenario.model_validate({**scenario, 'frames': frames})
    (directory / 'test.json').write_text(json.dumps({**scenario, 'frames': [dict(later, sequence=2)]}), encoding='utf-8')
    with pytest.raises(ValueError, match='consecutive sequences'):
        async with app.router.lifespan_context(app):
            pytest.fail('Startup should reject invalid fixtures')


@pytest.mark.parametrize('caption', [
    'No trucks and cars visible at Main Gate.', 'Possible smoke near Loading Bay.',
    'The maintenance log was updated.', 'A person is not visible at Parking.',
    'A truck might enter at Main Gate.',
    'A truck will enter at Main Gate.',
])
def test_extractor_skips_negative_uncertain_and_unknown_clauses(caption):
    assert extract_observations(caption) == []


def test_extractor_handles_new_subjects_in_conjoined_clauses():
    observations = extract_observations(
        'A delivery van [D-9] leaves the Garage and a pedestrian [A-71] walks near the Perimeter '
        'and a sedan parks at Loading Bay.'
    )
    assert [(obs.object_type, obs.track_id, obs.action, obs.object_zone) for obs in observations] == [
        ('vehicle', 'D-9', 'exit', 'Garage'), ('person', 'A-71', 'walking', 'Perimeter'),
        ('car', None, 'parked', 'Loading Bay'),
    ]
