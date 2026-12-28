import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.context import FrameAnalysis, Memory
from app.extractor import Observation
from app.models import MAX_RUNS, FrameInput, Scenario, utc_key

SCHEMA = '''
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    scenario_id TEXT NOT NULL,
    property_timezone TEXT NOT NULL,
    created_at TEXT NOT NULL,
    cursor INTEGER NOT NULL DEFAULT 0 CHECK (cursor >= 0)
);
CREATE TABLE IF NOT EXISTS frames (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    sequence INTEGER NOT NULL CHECK (sequence > 0),
    timestamp TEXT NOT NULL,
    timestamp_utc TEXT NOT NULL,
    caption TEXT NOT NULL,
    telemetry TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('fixture', 'custom')),
    PRIMARY KEY (run_id, sequence),
    UNIQUE (run_id, timestamp_utc)
);
CREATE TABLE IF NOT EXISTS observations (
    run_id TEXT NOT NULL,
    sequence INTEGER NOT NULL,
    ordinal INTEGER NOT NULL,
    object_type TEXT NOT NULL,
    descriptor TEXT NOT NULL,
    track_id TEXT,
    object_zone TEXT,
    action TEXT NOT NULL,
    association TEXT NOT NULL,
    evidence TEXT NOT NULL,
    PRIMARY KEY (run_id, sequence, ordinal),
    FOREIGN KEY (run_id, sequence) REFERENCES frames(run_id, sequence)
);
CREATE INDEX IF NOT EXISTS observations_by_type ON observations(run_id, object_type, sequence);
CREATE INDEX IF NOT EXISTS observations_by_track ON observations(run_id, track_id, sequence);
CREATE TABLE IF NOT EXISTS run_context (
    run_id TEXT PRIMARY KEY REFERENCES runs(run_id),
    memory TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS frame_analysis (
    run_id TEXT NOT NULL,
    sequence INTEGER NOT NULL,
    changes TEXT NOT NULL,
    PRIMARY KEY (run_id, sequence),
    FOREIGN KEY (run_id, sequence) REFERENCES frames(run_id, sequence)
);
'''


class MissingRun(Exception):
    pass


class RunLimitReached(Exception):
    pass


class Storage:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=5)) as connection, connection:
            connection.row_factory = sqlite3.Row
            connection.execute('PRAGMA foreign_keys = ON')
            connection.create_function('casefold', 1, str.casefold, deterministic=True)
            if write:
                connection.execute('BEGIN IMMEDIATE')
            yield connection

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.execute('PRAGMA journal_mode = WAL')
            connection.executescript('BEGIN IMMEDIATE;\n' + SCHEMA + '\nCOMMIT;')
        with self.connect(write=True) as connection:
            # Migrate prior ingests from archived evidence alone, once per nonempty run.
            legacy = connection.execute(
                '''SELECT runs.* FROM runs LEFT JOIN run_context USING (run_id)
                   WHERE runs.cursor > 0 AND run_context.run_id IS NULL'''
            ).fetchall()
            for run in legacy:
                memory = Memory()
                for sequence in range(1, run['cursor'] + 1):
                    frame = get_frame(connection, run['run_id'], sequence)
                    analyze_frame(connection, memory, frame, run['property_timezone'])
        self.check_health()

    def check_health(self) -> None:
        with self.connect() as connection:
            for table in ('runs', 'frames', 'observations', 'run_context', 'frame_analysis'):
                connection.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone()

    @contextmanager
    def snapshot(self, run_id: str):
        with self.connect() as connection:
            connection.execute('BEGIN')
            run = get_run(connection, run_id)
            yield connection, run

    def create_run(self, scenario: Scenario) -> dict:
        run_id = uuid4().hex
        with self.connect(write=True) as connection:
            if connection.execute('SELECT count(*) FROM runs').fetchone()[0] >= MAX_RUNS:
                raise RunLimitReached
            connection.execute(
                'INSERT INTO runs (run_id, scenario_id, property_timezone, created_at) VALUES (?, ?, ?, ?)',
                (run_id, scenario.scenario_id, scenario.property_timezone, utc_key(datetime.now(timezone.utc))),
            )
            return get_run(connection, run_id)

    def search_frames(
        self, run_id: str, *, object_type: str | None, object_query: str | None,
        caption_query: str | None, start: str | None, end: str | None, limit: int, offset: int,
    ) -> dict:
        predicates = ['frames.run_id = ?']
        params: list[str | int] = [run_id]
        for value, condition in (
            (start, 'timestamp_utc >= ?'),
            (end, 'timestamp_utc <= ?'),
            (caption_query, 'instr(casefold(caption), ?) > 0'),
        ):
            if value is not None:
                predicates.append(condition)
                params.append(value)

        observation_predicates = ['o.run_id = frames.run_id', 'o.sequence = frames.sequence']
        if object_type is not None:
            observation_predicates.append('o.object_type = ?')
            params.append(object_type)
        if object_query is not None:
            observation_predicates.append(
                '(instr(casefold(o.descriptor), ?) > 0 OR instr(casefold(coalesce(o.track_id, \'\')), ?) > 0 '
                'OR instr(o.object_type, ?) > 0)'
            )
            params.extend([object_query] * 3)
        if object_type is not None or object_query is not None:
            predicates.append('EXISTS (SELECT 1 FROM observations o WHERE ' + ' AND '.join(observation_predicates) + ')')

        where = ' AND '.join(predicates)
        with self.connect() as connection:
            connection.execute('BEGIN')
            get_run(connection, run_id)
            total = connection.execute('SELECT count(*) FROM frames WHERE ' + where, params).fetchone()[0]
            rows = connection.execute(
                'SELECT * FROM frames WHERE ' + where + ' ORDER BY timestamp_utc, sequence LIMIT ? OFFSET ?',
                [*params, limit, offset],
            ).fetchall()
            return {'items': [frame_payload(connection, row) for row in rows], 'total': total,
                    'limit': limit, 'offset': offset}


def get_run(connection: sqlite3.Connection, run_id: str) -> dict:
    row = connection.execute('SELECT * FROM runs WHERE run_id = ?', (run_id,)).fetchone()
    if row is None:
        raise MissingRun
    return dict(row)


def get_memory(connection: sqlite3.Connection, run_id: str) -> Memory:
    row = connection.execute('SELECT memory FROM run_context WHERE run_id = ?', (run_id,)).fetchone()
    return Memory.model_validate_json(row['memory']) if row else Memory()


def analyze_frame(connection: sqlite3.Connection, memory: Memory, frame: dict, property_timezone: str) -> dict:
    changes = FrameAnalysis(memory, frame, property_timezone).apply()
    connection.execute(
        'INSERT INTO frame_analysis (run_id, sequence, changes) VALUES (?, ?, ?)',
        (frame['run_id'], frame['sequence'], json.dumps(changes)),
    )
    connection.execute(
        '''INSERT INTO run_context (run_id, memory) VALUES (?, ?)
           ON CONFLICT(run_id) DO UPDATE SET memory = excluded.memory''',
        (frame['run_id'], memory.model_dump_json()),
    )
    return changes


def frame_changes(connection: sqlite3.Connection, run_id: str, sequence: int) -> dict:
    row = connection.execute(
        'SELECT changes FROM frame_analysis WHERE run_id = ? AND sequence = ?', (run_id, sequence)
    ).fetchone()
    return json.loads(row['changes'])


def history(connection: sqlite3.Connection, run_id: str) -> tuple[list[dict], list[dict]]:
    events = []
    incidents = {}
    rows = connection.execute(
        'SELECT changes FROM frame_analysis WHERE run_id = ? ORDER BY sequence', (run_id,)
    )
    for row in rows:
        changes = json.loads(row['changes'])
        events.extend(changes['events'])
        for incident in changes['new_alerts'] + changes['resolved_alerts']:
            incidents[incident['alert_id']] = incident
    return events, list(incidents.values())


def get_frame(connection: sqlite3.Connection, run_id: str, sequence: int) -> dict | None:
    row = connection.execute('SELECT * FROM frames WHERE run_id = ? AND sequence = ?', (run_id, sequence)).fetchone()
    return frame_payload(connection, row) if row else None


def frame_payload(connection: sqlite3.Connection, row: sqlite3.Row) -> dict:
    observations = connection.execute(
        '''SELECT object_type, descriptor, track_id, object_zone, action, association, evidence
           FROM observations WHERE run_id = ? AND sequence = ? ORDER BY ordinal''',
        (row['run_id'], row['sequence']),
    ).fetchall()
    result = dict(row)
    result['frame_id'] = result['sequence']
    result['telemetry'] = json.loads(row['telemetry'])
    result['observations'] = [dict(observation) for observation in observations]
    return result


def insert_frame(
    connection: sqlite3.Connection, run_id: str, sequence: int, frame: FrameInput, source: str,
    observations: list[Observation],
) -> dict:
    connection.execute(
        '''INSERT INTO frames (run_id, sequence, timestamp, timestamp_utc, caption, telemetry, source)
           VALUES (?, ?, ?, ?, ?, ?, ?)''',
        (run_id, sequence, frame.timestamp.isoformat(), utc_key(frame.timestamp), frame.caption,
         json.dumps(frame.telemetry.model_dump(exclude_none=True)), source),
    )
    connection.executemany(
        '''INSERT INTO observations (run_id, sequence, ordinal, object_type, descriptor, track_id,
                                     object_zone, action, association, evidence)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
        [(run_id, sequence, ordinal, obs.object_type, obs.descriptor, obs.track_id,
          obs.object_zone, obs.action, obs.association, obs.evidence)
         for ordinal, obs in enumerate(observations, 1)],
    )
    connection.execute('UPDATE runs SET cursor = ? WHERE run_id = ?', (sequence, run_id))
    return get_frame(connection, run_id, sequence)
