# Drone Security Analyst Agent

A prototype "security guard brain" for a docked drone that patrols a fixed property every day.
It ingests simulated **telemetry + video-frame descriptions**, recognises vehicles / people / animals /
hazards, keeps a per-object memory across the whole day, raises **real-time alerts** from explainable
rules, indexes **every frame** in a searchable database, and answers **follow-up questions** about the video.

```
Logs   : Blue Ford F150 spotted at Garage, 12:00
Alert  : [HIGH] Person (dark hoodie) loitering at Main Gate, 00:01 (60s in place, night)
Query  : "show all truck events"  ->  7 matching frames, each with time, zone, caption
```

No API key, GPU, internet connection or paid service is needed. Core code uses only the Python standard
library (SQLite + FTS5 ship with Python); `pytest`, `matplotlib` and `reportlab` are only for tests/figures/report.

## Quick start (Windows PowerShell; Linux/macOS identical apart from the venv activate line)

```powershell
cd drone-security-analyst
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

python -m drone_analyst demo            # runs the simulated day, then asks sample questions
python -m pytest -q                     # 85 tests
```

Developed and tested on Python 3.11 (3.9+ should work but is untested). SQLite must have FTS5 (true for standard CPython builds).

## Commands

| Command | What it does |
|---|---|
| `python -m drone_analyst run data/demo_day.txt` | Process a scenario frame by frame; prints log lines, alerts and the recommended action. `--quiet` shows only logs/alerts, `--speed 600` replays with real-time pacing for screen recordings. |
| `python -m drone_analyst demo` | `run` + one-line summary + six sample follow-up questions. |
| `python -m drone_analyst ask "how many times did the blue truck enter?"` | Ask the agent anything about the indexed video. |
| `python -m drone_analyst chat` | Interactive session; pronouns work ("when was the Honda last seen?" then "how many times did **it** come back?"). |
| `python -m drone_analyst query --object truck` | Structured index query. Also `--zone Garage`, `--from 12:00 --to 13:00`, `--when "at night"`, `--text "hoodie"`, `--activity intrusion`. |
| `python -m drone_analyst logs` / `alerts [--min-severity high]` / `summary [--one-line]` | Event log, alert list, day summary. |
| `python -m drone_analyst bench --frames 100000` | Scalability test on synthetic frames (ingest throughput, query latency, memory). |

Run the emergency stress scenario: `python -m drone_analyst run data/emergency.txt --db outputs/emergency.db`.
Pre-generated outputs are in [`outputs/`](outputs) (run logs, summary, benchmark JSON).

## Scenario format (how video + telemetry are simulated)

```
# date: 2026-11-26
12:00:00 | Garage    | alt=30 bat=100 pos=-10,15 | Blue Ford F150 truck parked at garage
12:20:00 | Main Gate | pos=40,60                 | Blue Ford F150 truck exits through main gate; Man in grey jacket leaves
```

`time | zone the drone is observing | telemetry overrides (carry forward) | caption`. The caption plays the
role of the VLM output; `;` separates independent clauses. Bad lines fail with the line number.
You can write your own scenarios and run them with `python -m drone_analyst run my_day.txt`.

## Repository layout

```
drone_analyst/
  models.py       dataclasses: Telemetry, Frame, Detection, Event, Alert, Activity, Severity
  config.py       loads config/default.json (night hours, thresholds, geofence, allow-list)
  scenario.py     parses the simulated telemetry+frame file
  perception.py   caption -> structured detections; Analyzer interface (CaptionAnalyzer = VLM plug-in point)
  context.py      EntityTracker (long-term memory), RollingWindow (short-term), ContextManager
  rules.py        11 alert rules, cooldown de-duplication, recommended actions
  index.py        SQLite + FTS5 frame index: search by time / object / zone / activity / text
  summary.py      one-line + daily summaries, size-bounded LLM context text
  agent.py        SecurityAgent: intent planner + index tools -> cited answers (follow-up Q&A)
  pipeline.py     streaming pipeline tying everything together
  simulator.py    synthetic frame generator for the scalability test
  bench.py        scalability benchmark
  cli.py          command-line interface
config/default.json   all thresholds in one place
data/                 demo_day.txt (37 frames), emergency.txt
tests/                85 pytest tests
docs/                 feature spec, architecture, testing, AI usage, demo script, report, figures
outputs/              sample run logs, summary, benchmark results
```

## Design decisions (short version; the full reasoning is in `docs/` and the PDF report)

1. **Text-simulated frames, real pipeline.** The brief asks for simulated captions. The parser is deterministic
   so tests are exact; the `Analyzer` interface means a real VLM (BLIP, LLaVA, ...) only has to return a
   caption string - `tests/test_pipeline.py::test_vlm_adapter_plugs_in_without_touching_downstream_code` proves it.
2. **Three memory tiers** instead of "stuff everything in a prompt": entity tracker (grows with *distinct objects*),
   rolling window (bounded), SQLite index (whole video, on disk). 100,000 frames -> still 16 tracked entities.
3. **SQLite + FTS5 as the frame index.** Zero infrastructure, transactional, BM25 text search plus exact filters on
   kind/subtype/entity/zone/time-of-day (including windows that wrap midnight). Query-side synonym expansion
   (`pickup`/`lorry` -> `truck`, `intruder` -> `person`).
4. **Explainable rules, not a black box.** Each alert has a rule name, evidence text, severity and a recommended
   action. Cooldowns stop one person standing at a gate from producing 20 alerts.
5. **Cross-frame reasoning.** "Blue Ford F150 entered 2 times today (12:00, 15:40)" and "previously flagged
   person returned" need memory of earlier frames - this is what the context manager is for.
6. **Agent = planner + tools over the index.** Every answer is built from index rows and cites times/frames, so it
   cannot invent events. No LLM is required; an LLM could replace the planner later without changing the tools.

## Alert rules

| Rule | Fires when | Severity |
|---|---|---|
| `after_hours_presence` | person / non-allow-listed vehicle on property 22:00-05:00 | HIGH (person) / WARNING |
| `loitering` | person stationary in one zone >= 60 s at night (300 s by day) | HIGH / WARNING |
| `repeat_visitor` | unknown vehicle enters >= 2x/day; previously-flagged person returns | WARNING-HIGH |
| `intrusion` | climbing / cutting / forcing | CRITICAL |
| `suspicious_behaviour` | peering, trying door handles, crouching, hiding | HIGH (night) |
| `hazard` | smoke / fire (CRITICAL), leak (HIGH) | CRITICAL |
| `gate_left_open` | gate/door open >= 10 min | WARNING / HIGH (night) |
| `low_battery`, `altitude_violation`, `geofence_breach`, `gps_lost` | drone telemetry limits | WARNING / CRITICAL |

Everything is tunable in [`config/default.json`](config/default.json), including the allow-list of known vehicles.

## Known limitations (honest list)

* The perception parser understands the controlled vocabulary in `perception.py`, not arbitrary prose.
* Person identity is a clothing descriptor (`person:dark-hoodie`), so two different people in similar clothing merge.
* Vehicle identity is colour+make+model (or plate if present). "Blue Ford truck" and "Blue Ford F150 truck" are different ids.
* Frames must arrive in time order; late frames are indexed but not tracked or rule-checked.
* I did **not** run a real vision model: no image data was used. See "Future work" in the report.
* Benchmark numbers come from synthetic frames on one laptop (with `tracemalloc` on, which slows ingest); treat them as order-of-magnitude.

## AI tools used

Built with **Claude Code** (Claude Sonnet 5.5) as the pair-programmer. See [`docs/ai_usage.md`](docs/ai_usage.md) for what it generated,
what I changed, and the bugs we found by running the code.

## Documentation

* [`docs/feature_spec.md`](docs/feature_spec.md) - value to property owners + key requirements
* [`docs/architecture.md`](docs/architecture.md) - architecture + flow diagrams ([PNG](docs/figures/architecture.png))
* [`docs/testing.md`](docs/testing.md) - how the system was validated
* [`docs/ai_usage.md`](docs/ai_usage.md) - AI-assisted workflow
* [`docs/demo_script.md`](docs/demo_script.md) - screen-recording script with narration
* [`docs/report.pdf`](docs/report.pdf) - written report
