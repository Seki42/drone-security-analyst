# Drone Security Analyst

A browser dashboard and API for replaying synthetic drone captions and telemetry. Each processed frame keeps its original caption, telemetry, timestamps and caption-derived observations in a searchable SQLite archive. The agent tracks explicit labels, logs activity and raises rule-based alerts as the frames arrive.

## Run locally

Use Python 3.11 or 3.12. Set up a virtual environment once. From the project folder in Windows PowerShell, run the following. Substitute `-3.11` if that is your installed version.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Start the service from the project folder. On Windows, press Ctrl+C in the server terminal to stop it.

```powershell
.\.venv\Scripts\python.exe -m app.main
```

On Linux, create the environment with `python3.12 -m venv .venv` and use `.venv/bin/python` in the install, start and test commands.

1. Open the [dashboard](http://127.0.0.1:8000/) and choose **Routine patrol**. Click **Step** once. Frame 1 shows truck V-101 at Main Gate and the drone at Perimeter. The schematic shows zone associations. Marker positions are illustrative.
2. Click **Resume** and let the replay finish. Ask “How many visits for V-101?” and inspect the cited frames. In **Archive**, search for `truck` from 12:01:10 through 12:01:30 on 28 December 2026, property time. Expect frames 8–10.
3. Choose **Night gate** in **Surveillance**. Step to frame 6 and open the warning. Click a source frame to inspect the original evidence. At frame 8, the evidence ends. Physical conditions remain unverified.
4. Choose **Safety monitoring** and step to frame 3 to see simultaneous smoke and battery alerts. Switch to **Intelligence** to review the history.
5. Use **Add frame** for synthetic input. During an unfinished replay this starts a separate custom run on submission. After a completed replay it appends to the current run. **Reset** starts a new run. Reloading the same tab restores the current run at its last committed cursor.

The [health endpoint](http://127.0.0.1:8000/health) returns `{"status":"ok","mode":"simulation"}` on a healthy instance. The [OpenAPI schema](http://127.0.0.1:8000/openapi.json) and dashboard are served locally and work offline after installation.

## API and data

For Render setup, see [Render deployment](RENDER_SETUP.md).

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/scenarios` | Scenario metadata and fixture time bounds |
| POST | `/api/runs` | Create a run with `{"scenario_id":"routine"}` or choose `night_gate`, `safety`, or `custom` |
| GET | `/api/runs/{run_id}/state` | Cursor, latest processed frame and events, tracks, eligible presence durations and active alerts |
| GET | `/api/runs/{run_id}/dashboard` | Consistent snapshot of the processed evidence, summary, activity, alerts, tracks and simulation settings |
| POST | `/api/runs/{run_id}/step` | Process one fixture frame with `{"expected_cursor":0}` for the first step |
| POST | `/api/runs/{run_id}/frames` | Append one synthetic frame with the current `expected_cursor`, offset `timestamp`, `caption`, and `telemetry` |
| GET | `/api/runs/{run_id}/frames` | Search processed frames by `object_type`, `object`, `q`, `start`, `end`, `limit`, and `offset` |
| GET | `/api/runs/{run_id}/frames/{frame_id}` | Read one processed frame and its observations |
| GET | `/api/runs/{run_id}/events` | Chronological activity and incident transitions, paged by `limit` and `offset` |
| GET | `/api/runs/{run_id}/alerts` | Active and resolved alerts, paged in trigger order |
| GET | `/api/runs/{run_id}/summary` | One-sentence session summary and source references |
| POST | `/api/runs/{run_id}/ask` | Ask a supported question about the processed evidence |

The `object` filter matches literal, case-insensitive text in an extracted type, descriptor or track ID. Use `object_type` for an exact category such as `truck`, and `q` for literal caption search. Time bounds are inclusive and compared in UTC. Results include the supplied offset timestamp and the UTC timestamp. A cursor retry returns the original stored frame and the current run cursor. A stale cursor with a conflicting operation or payload returns HTTP 409.

Use a `custom` run for immediate custom input or complete a fixture before appending. Send the following example as JSON to the frame endpoint for a new `custom` run. Each later frame must have a strictly later timestamp. Submit synthetic data only.

```json
{
  "expected_cursor": 0,
  "timestamp": "2026-12-29T01:00:00+05:30",
  "caption": "A green delivery lorry [ZX-915] arrived near Parking.",
  "telemetry": {
    "drone_zone": "Garage",
    "altitude_m": 17,
    "speed_mps": 1.5,
    "heading_deg": 90,
    "battery_pct": 71
  }
}
```

The extractor supports direct synthetic statements about people, vehicles and smoke, along with common actions, bracketed track labels and the five fixture zones. It skips supported negations and uncertainty cues and indexes the original caption even when it extracts no observation. It handles simple independent clauses. Complex wording may produce incomplete observations. Unlabeled tracks and unrecognized object zones stay unknown. Drone telemetry is stored separately from caption-derived locations.

Runs have independent cursors and opaque IDs. Anyone holding a run ID can access that synthetic run. The service holds up to 1,000 runs and 500 frames per run and uses one worker. Set `DATA_DIR` to choose the SQLite directory, `PORT` to choose the listening port, or `HOST` to change the default loopback address `127.0.0.1`. The default database is `data/drone_security.sqlite3` and persists across local restarts.

## Context and evidence

Each successful frame write also saves the run's current memory and that frame's `events`, `new_alerts` and `resolved_alerts` in one SQLite transaction. Retries return the original changes with `replayed: true`. Read the current state or alert history to check the latest incident status. Older archives gain context on startup from stored observations and telemetry through their saved cursor. Each observation belongs to its enclosing frame. Event, alert and answer references carry a run-local frame ID and offset timestamp.

The synthetic scenarios use property time in Asia/Kolkata (UTC+05:30). The policy in `app/policy.py` uses these assumptions.

- **After-hours presence** triggers one WARNING after at least 30 seconds of continuous, explicitly labeled person observations at Main Gate between 22:00 inclusive and 06:00 exclusive. Eligibility starts at the first qualifying observation. An exit, missing or ambiguous observation, zone change, end of the time window or gap over 20 seconds breaks continuity.
- **Vehicle visits** count explicit entries. A subsequent entry requires an intervening exit for the same label. A return produces an INFO event citing both entries and the exit. Unlabeled observations stay independent. Conflicting labels produce an ambiguity event.
- **Battery** triggers one WARNING at or below 20% and recovers above 25%.
- **Potential smoke** triggers a HIGH alert per named zone with an affirmative report. The episode closes on the first frame without a continuing affirmative report for that zone, including clearance or absence. Closure records the end of supporting evidence. Physical safety still requires human verification.

Send a request such as `{"question":"How many visits for V-101?"}` to the run's `/ask` endpoint. Other supported examples include “Which objects are present?” for the latest frame, “What objects were seen?” for the history, “Why did the gate alert trigger?”, “What alerts were raised and why?” and “Summary”. Activity questions such as “What happened at Main Gate?” accept optional inclusive `start` and `end` ISO timestamps in the JSON body. Answers use a fixed question grammar and return source references. Unsupported questions return `supported: false`.

## Run tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m tests.benchmark
```

The optional browser checks use a separate test environment with Playwright 1.66.1 and a local Chrome installation. Run `python -m tests.browser_smoke` from that environment with the application dependencies available. The checks use a temporary SQLite database, an ephemeral loopback port and isolated browser contexts. Screenshots go to `data/gate3/`.

The benchmark feeds the same 28 synthetic frames to both methods. The stateless comparator counts every labeled truck sighting as a visit and emits on each after-hours person observation at the gate excluding exits, each affirmative zoned smoke observation and each battery reading at or below 20%. The contextual method processes the same inputs through the application's transactional ingest path. Only the scorer reads the independent episode and visit labels in `tests/benchmark_labels.json`.

| Measured on the supplied scenarios | Stateless | Contextual |
| --- | ---: | ---: |
| Alerts emitted | 11 | 3 |
| Episodes caught on the trigger frame | 3 | 3 |
| Premature emissions | 2 | 0 |
| Duplicate emissions | 5 | 0 |
| Alerts outside a labeled episode | 1 | 0 |
| Missed episodes | 0 | 0 |
| V-101 visit count, expected 2 | 7 | 2 |
| V-102 visit count, expected 1 | 2 | 1 |

These counts measure agreement with the specified policy on three synthetic scenarios. They provide no estimate of real-world visual detection accuracy. Timing printed by the benchmark covers sequential contextual ingestion with SQLite on the local machine and varies by run.
