from app.extractor import extract_observations
from app.models import MAX_FRAMES, FrameInput, Scenario, utc_key
from app.storage import Storage, analyze_frame, frame_changes, get_frame, get_memory, get_run, insert_frame


class FrameConflict(Exception):
    pass


def process_next_frame(
    storage: Storage, scenarios: dict[str, Scenario], run_id: str, expected_cursor: int,
    custom_frame: FrameInput | None = None,
) -> dict:
    """Extract observations, persist evidence, and advance the cursor in one transaction."""
    with storage.connect(write=True) as connection:
        run = get_run(connection, run_id)
        cursor = run['cursor']
        scenario = scenarios.get(run['scenario_id'])
        if scenario is None:
            raise FrameConflict('This run’s source scenario is unavailable.')
        fixture_count = len(scenario.frames)
        sequence = expected_cursor + 1

        if expected_cursor > cursor:
            raise FrameConflict(f'Expected cursor {expected_cursor} is ahead of the current cursor {cursor}.')
        if expected_cursor < cursor:
            previous = get_frame(connection, run_id, sequence)
            if previous and (
                (custom_frame is None and previous['source'] == 'fixture')
                or (custom_frame is not None and same_custom_frame(previous, custom_frame))
            ):
                return {
                    **step_result(cursor, fixture_count, previous, replayed=True),
                    **frame_changes(connection, run_id, sequence),
                }
            raise FrameConflict(f'Cursor {expected_cursor} was already used. Current cursor is {cursor}.')

        if custom_frame is None:
            if cursor >= fixture_count:
                return step_result(cursor, fixture_count, None)
            frame, source = scenario.frames[cursor], 'fixture'
        else:
            if cursor < fixture_count:
                raise FrameConflict('Finish the scenario before appending, or create a Custom synthetic frames run.')
            if cursor >= MAX_FRAMES:
                raise FrameConflict(f'This run has reached its {MAX_FRAMES}-frame limit.')
            frame, source = custom_frame, 'custom'

        latest = get_frame(connection, run_id, cursor) if cursor else None
        if latest and utc_key(frame.timestamp) <= latest['timestamp_utc']:
            raise FrameConflict('Frame time must be strictly later than the most recent processed frame.')
        stored = insert_frame(connection, run_id, sequence, frame, source, extract_observations(frame.caption))
        changes = analyze_frame(connection, get_memory(connection, run_id), stored, run['property_timezone'])
        return {**step_result(sequence, fixture_count, stored), **changes}


def same_custom_frame(previous: dict, frame: FrameInput) -> bool:
    return (
        previous['source'] == 'custom'
        and previous['caption'] == frame.caption
        and previous['timestamp'] == frame.timestamp.isoformat()
        and previous['telemetry'] == frame.telemetry.model_dump(exclude_none=True)
    )


def step_result(cursor: int, fixture_count: int, frame: dict | None, *, replayed: bool = False) -> dict:
    return {'cursor': cursor, 'fixture_complete': cursor >= fixture_count, 'frame': frame, 'replayed': replayed}
