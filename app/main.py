import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Path as ApiPath, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Receive, Scope, Send

from app.agent import FrameConflict, process_next_frame
from app.extractor import ZONES
from app.intelligence import Intelligence
from app.policy import LOITER_SECONDS, PROPERTY_TIMES
from app.models import (
    MAX_BODY_BYTES, MAX_FRAMES, CustomFrameRequest, ObjectType, QuestionRequest, RunRequest, StepRequest,
    parse_timestamp, utc_key,
)
from app.query import summary
from app.scenarios import load_scenarios, scenario_metadata
from app.storage import MissingRun, RunLimitReached, Storage, frame_changes, get_frame, get_memory, get_run, history

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
RunId = Annotated[str, ApiPath(pattern=r'^[a-f0-9]{32}$')]
FrameId = Annotated[int, ApiPath(ge=1, le=MAX_FRAMES)]
SearchText = Annotated[str | None, Query(min_length=1, max_length=160, pattern=r'\S')]
TimeFilter = Annotated[str | None, Query(max_length=40)]


def time_range(start: str | None, end: str | None):
    try:
        lower = parse_timestamp(start) if start is not None else None
        upper = parse_timestamp(end) if end is not None else None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if lower and upper and lower > upper:
        raise HTTPException(status_code=422, detail='Start time must be at or before end time.')
    return lower, upper


class LimitRequestBody:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http' or scope['method'] != 'POST':
            await self.app(scope, receive, send)
            return

        content: bytearray | None = bytearray()
        while True:
            message = await receive()
            if message['type'] == 'http.disconnect':
                return
            chunk = message.get('body', b'')
            if len(content) + len(chunk) > MAX_BODY_BYTES:
                response = JSONResponse({'detail': f'Request body exceeds {MAX_BODY_BYTES} bytes.'}, status_code=413)
                await response(scope, receive, send)
                return
            content.extend(chunk)
            if not message.get('more_body'):
                break

        async def read_body():
            nonlocal content
            if content is not None:
                body = bytes(content)
                content = None
                return {'type': 'http.request', 'body': body, 'more_body': False}
            return await receive()

        await self.app(scope, read_body, send)


def create_app(*, data_dir: Path | None = None, scenario_dir: Path = ROOT / 'scenarios',
               groq_key: str = '') -> FastAPI:
    directory = data_dir if data_dir is not None else Path(os.environ.get('DATA_DIR', ROOT / 'data'))
    storage = Storage(directory / 'drone_security.sqlite3')

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.scenarios = load_scenarios(scenario_dir)
        storage.initialize()
        yield

    app = FastAPI(
        title='Drone Security Analyst',
        description='Ingest and search synthetic drone captions and telemetry.',
        version='0.3.0',
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.add_middleware(LimitRequestBody)
    app.state.intelligence = Intelligence(groq_key.strip())
    app.mount('/static', StaticFiles(directory=APP_DIR / 'static'), name='static')

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        errors = [{'field': '.'.join(map(str, error['loc'])), 'message': error['msg']} for error in exc.errors()]
        return JSONResponse({'detail': errors}, status_code=422)

    @app.exception_handler(MissingRun)
    async def missing_run(request: Request, exc: MissingRun):
        return JSONResponse({'detail': 'Run not found. Create a fresh run from the scenario list.'}, status_code=404)

    @app.exception_handler(FrameConflict)
    async def frame_conflict(request: Request, exc: FrameConflict):
        return JSONResponse({'detail': str(exc)}, status_code=409)

    @app.exception_handler(RunLimitReached)
    async def run_limit(request: Request, exc: RunLimitReached):
        return JSONResponse({'detail': 'This instance has reached its synthetic run capacity.'}, status_code=429)

    @app.get('/', include_in_schema=False)
    def dashboard():
        return FileResponse(APP_DIR / 'static' / 'index.html', media_type='text/html')

    @app.get('/health')
    def health():
        try:
            storage.check_health()
        except sqlite3.Error as exc:
            raise HTTPException(status_code=503, detail='Frame database unavailable.') from exc
        return {'status': 'ok', 'mode': 'simulation'}

    @app.get('/api/scenarios')
    def list_scenarios():
        return [scenario_metadata(scenario) for scenario in app.state.scenarios.values()]

    @app.post('/api/runs', status_code=201)
    def create_run(body: RunRequest):
        scenario = app.state.scenarios.get(body.scenario_id)
        if scenario is None:
            raise HTTPException(status_code=404, detail='Unknown synthetic scenario.')
        return {**storage.create_run(scenario), 'fixture_frame_count': len(scenario.frames)}

    @app.get('/api/runs/{run_id}/state')
    def run_state(run_id: RunId):
        with storage.snapshot(run_id) as (connection, run):
            scenario = app.state.scenarios.get(run['scenario_id'])
            cursor = run['cursor']
            return {
                **run,
                **get_memory(connection, run_id).public_state(cursor),
                'fixture_frame_count': len(scenario.frames) if scenario else None,
                'latest_frame': get_frame(connection, run_id, cursor),
                'latest_events': frame_changes(connection, run_id, cursor)['events'] if cursor else [],
            }

    @app.get('/api/runs/{run_id}/events')
    def events(run_id: RunId, limit: Annotated[int, Query(ge=1, le=100)] = 50,
               offset: Annotated[int, Query(ge=0)] = 0):
        with storage.snapshot(run_id) as (connection, _):
            items, _ = history(connection, run_id)
            return {'items': items[offset:offset + limit], 'total': len(items), 'limit': limit, 'offset': offset}

    @app.get('/api/runs/{run_id}/dashboard')
    def dashboard_state(run_id: RunId):
        # Read everything needed for one redraw at the same committed cursor.
        with storage.snapshot(run_id) as (connection, run):
            events, alerts = history(connection, run_id)
            scenario = app.state.scenarios.get(run['scenario_id'])
            if scenario is None:
                raise MissingRun
            zone = PROPERTY_TIMES[run['property_timezone']]
            return {
                **run, **get_memory(connection, run_id).public_state(run['cursor']),
                'fixture_frame_count': len(scenario.frames),
                'latest_frame': get_frame(connection, run_id, run['cursor']),
                'events': events, 'alerts': alerts, 'summary': summary(events, alerts),
                'zones': list(ZONES.values()), 'loiter_seconds': LOITER_SECONDS,
                'offset_minutes': int(zone.utcoffset(None).total_seconds() / 60),
                'max_frames': MAX_FRAMES,
                'ai_enabled': app.state.intelligence.enabled,
            }

    @app.get('/api/runs/{run_id}/alerts')
    def alerts(run_id: RunId, limit: Annotated[int, Query(ge=1, le=100)] = 50,
               offset: Annotated[int, Query(ge=0)] = 0):
        with storage.snapshot(run_id) as (connection, _):
            _, items = history(connection, run_id)
            return {'items': items[offset:offset + limit], 'total': len(items), 'limit': limit, 'offset': offset}

    @app.get('/api/runs/{run_id}/summary')
    def run_summary(run_id: RunId):
        with storage.snapshot(run_id) as (connection, _):
            return summary(*history(connection, run_id))

    def processed_evidence(run_id):
        with storage.snapshot(run_id) as (connection, run):
            return (run_id, run['cursor']), *history(connection, run_id)

    @app.post('/api/runs/{run_id}/summary')
    async def compose_summary(run_id: RunId):
        snapshot, events, alerts = await run_in_threadpool(processed_evidence, run_id)
        result = await app.state.intelligence.summarize(snapshot, events, alerts)
        return {**result, 'cursor': snapshot[1]}

    @app.post('/api/runs/{run_id}/ask')
    async def ask_question(run_id: RunId, body: QuestionRequest):
        start, end = time_range(body.start, body.end)
        snapshot, events, alerts = await run_in_threadpool(processed_evidence, run_id)
        result = await app.state.intelligence.answer(snapshot, body.question, events, alerts, start, end)
        return {**result, 'cursor': snapshot[1]}

    @app.post('/api/runs/{run_id}/step')
    def step(run_id: RunId, body: StepRequest):
        return process_next_frame(storage, app.state.scenarios, run_id, body.expected_cursor)

    @app.post('/api/runs/{run_id}/frames', status_code=201)
    def add_frame(run_id: RunId, body: CustomFrameRequest):
        return process_next_frame(storage, app.state.scenarios, run_id, body.expected_cursor, custom_frame=body)

    @app.get('/api/runs/{run_id}/frames')
    def archive(
        run_id: RunId, object_type: ObjectType | None = None,
        object_query: Annotated[str | None, Query(alias='object', min_length=1, max_length=160, pattern=r'\S')] = None,
        q: SearchText = None, start: TimeFilter = None, end: TimeFilter = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        offset: Annotated[int, Query(ge=0, le=MAX_FRAMES)] = 0,
    ):
        lower, upper = time_range(start, end)
        return storage.search_frames(
            run_id, object_type=object_type, object_query=object_query.strip().casefold() if object_query else None,
            caption_query=q.strip().casefold() if q else None, start=utc_key(lower) if lower else None,
            end=utc_key(upper) if upper else None, limit=limit, offset=offset,
        )

    @app.get('/api/runs/{run_id}/frames/{frame_id}')
    def frame_detail(run_id: RunId, frame_id: FrameId):
        with storage.connect() as connection:
            get_run(connection, run_id)
            frame = get_frame(connection, run_id, frame_id)
            if frame is None:
                raise HTTPException(status_code=404, detail='Processed frame not found in this run.')
            return frame

    return app


app = create_app(groq_key=os.getenv('GROQ_API_KEY', ''))


if __name__ == '__main__':
    import uvicorn

    uvicorn.run(app, host=os.environ.get('HOST', '127.0.0.1'), port=int(os.environ.get('PORT', '8000')),
                access_log=False)
