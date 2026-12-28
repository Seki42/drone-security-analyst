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

## Optional language assistance

The default app works without a model. Optional model assistance uses **Groq Free** with the server-side environment variable `GROQ_API_KEY`. Use synthetic inputs only and keep billing disabled. Configure the optional key in the Render dashboard. [Render deployment](RENDER_SETUP.md)

- **Rule-based** is the live summary during playback. Neither stepping nor opening a tab contacts Groq. After processing at least one frame, use **Intelligence → Generate AI summary** to pause and compose a sentence for that snapshot, or ask for a summary. Advancing resets the summary to the latest local counts.
- **AI-composed** means Groq's `openai/gpt-oss-20b` selected wording and emphasis from verified phrases. Only aggregate options and frame counts are sent for summaries. The server checks every choice, renders one sentence and attaches the local source frames.
- **AI-interpreted** means the model classified a conversational question such as “Does anything still need my attention?” The question text may be sent to Groq, including labels typed into it. Keep personal or sensitive information out of the demo. The server derives filters locally and retrieves facts and citations from one run. Standard queries like “How many visits for V-101?” use local rules directly.
- **Rule-based · AI fallback** indicates that local rules handled a failed, invalid, busy or rate-limited request. If local rules cannot interpret a question, the UI lists supported formats. A loss of smoke or presence evidence leaves physical status unverified.

The optional provider has a four-second deadline, one concurrent request, up to six attempts per rolling minute and 60 per rolling day **per process**. Failed transport or service requests pause attempts for 15 seconds, or 60 seconds after HTTP 429. Successful selections are cached in memory for five minutes, keyed by run, processed cursor and request. Limits and cache reset on restart. Provider quotas can be lower. No model call writes the archive, advances playback or changes a policy decision.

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
| POST | `/api/runs/{run_id}/summary` | Explicit optional AI composition or the deterministic summary, with source and cursor |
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

## Offline Agent Evaluation

Open **Intelligence → Agent Evaluation** and choose **Original** or **Holdout**. The panel reads a saved aggregate from `app/static/evaluation.json`. It never runs an experiment, accesses the current session or calls an AI provider. The eight test-only scenarios in `tests/holdout/scenarios/` stay out of the live scenario menu. The separate `tests/holdout/expected.json` specifies 16 incident episodes and six labeled truck visit counts before scoring.

Run both comparisons locally with the first command. Use the second only when intentionally replacing the displayed measurements with a new run.

```powershell
.\.venv\Scripts\python.exe -B -m tests.evaluation
.\.venv\Scripts\python.exe -B -m tests.evaluation --write
```

Both paths use the original caption extractor. An incident matches by rule, label, zone and frame interval. The first qualifying emission at or after the target counts as detected. Later first matches also count as late. Earlier emissions are premature, additional qualifying emissions are duplicates and unmatched emissions count as false under this policy. Citation coverage checks that the trigger frame is present, timestamps match and no future sources are cited. Visit correctness counts exact matches per labeled truck, including a parked truck with no observed entry.

| Holdout · 76 synthetic frames | Stateless | Contextual |
|---|---:|---:|
| Alerts | 49 | 15 |
| Detected / expected | 15 / 16 | 15 / 16 |
| On time / late / missed | 14 / 1 / 1 | 14 / 1 / 1 |
| Premature / duplicate / false | 12 / 11 / 11 | 0 / 0 / 0 |
| Alerts with valid citations | 49 / 49 | 15 / 15 |
| Correct visit counts | 2 / 6 | 6 / 6 |

Both methods detected Loading Bay smoke one frame late and missed Garage smoke in the varied-language case. The extractor missed phrases such as “Smoke hangs over the Loading Bay” and “Smoke spreads through Garage”. Memory reduced repeated alerts but could not recover missing observations.

The evaluator uses five sequential passes per dataset with a fresh SQLite database each pass. It checks for identical counts, triggers and visit counts across passes and reports one set of counts. Timing uses all per-frame samples. The contextual path includes SQLite writes, while the stateless path measures only local cue processing. The 95th percentile uses nearest rank. Startup, HTTP, browser, scoring and model calls are excluded. These small, purpose-written challenges exercise policy boundaries. They cannot establish deployment capacity or accuracy on real footage.
