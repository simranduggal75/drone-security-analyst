# Testing documentation

Run everything: `python -m pytest -q` -> **85 tests, all passing** (about 4 s).

## Strategy
Tests are written at four levels, and every behaviour in the assignment's "expected sample output" has a
dedicated test.

| Level | File | What it proves |
|---|---|---|
| Unit - perception | `tests/test_perception.py` | "truck logged correctly" (kind, subtype, label, entity id, zone, activity), plate identity, `F-150` = `F150`, delivery *van* is not a *person*, mixed clauses, intrusion/suspicious vocabulary, idle frames, hazards, gate-open state, zone fallback |
| Unit - rules | `tests/test_rules.py` | "alert triggered at midnight" (exactly one loiter alert at 00:01, HIGH, correct text); **negative** cases (not before 60 s, not by day, walking is not loitering, dwell resets after a gap); cooldown; allow-list; night-window boundaries; repeat visitor; flagged-person escalation; intrusion; fire; gate open; battery escalation; altitude/geofence/GPS; docked drone at 0 m is not a violation |
| Component - index & context | `tests/test_index.py`, `tests/test_context.py` | "show all truck events"; synonyms; entity/time/zone/activity filters; **midnight-wrapping time windows**; FTS query injection safety; persistence round-trip; visit counting; long-absence = new visit; repeat EXIT does not inflate visits; memory independent of frame count; bounded window; bounded LLM context |
| Agent | `tests/test_agent.py` | Time-window parsing (6 phrasings); "what objects were in the video?"; truck events; "how many times did the blue truck enter?"; one-sentence summary; alerts at night only; recommendations ordered by severity with security before drone-health; **pronoun follow-ups**; every cited frame id exists |
| End-to-end / dynamic | `tests/test_pipeline.py` | Sample output from the brief (log line, alert, queryable index); full list of rules the demo day triggers; **emergency scenario** (suspicious -> intrusion -> fire -> battery critical, in order, same-frame latency); out-of-order frames; streaming == batch; garbage input (empty, 5,000 chars, unicode, SQL-looking text); scenario errors name the line; CLI end-to-end; VLM adapter; benchmark smoke test |

## Scenarios used
* `data/demo_day.txt` - 37 frames, 12 sorties across 24 h: midnight loitering, fox, owner's car (allow-listed),
  parcel delivery (normal day-time activity that must *not* alert), altitude/geofence/GPS anomalies, contractor truck
  visit 1, low battery, **same truck visit 2**, gate left open, hooded person returns and climbs the fence, fire.
* `data/emergency.txt` - 6 frames in 2.5 minutes with several overlapping incidents.
* `simulator.random_stream` - deterministic synthetic frames for the scalability test (seeded).

## Dynamic inputs and emergency responses
* **Same-frame latency:** `test_alert_fires_on_the_same_frame_that_triggers_it` - no alert on the quiet frame, alert
  on the very next frame that contains the climbing person.
* **Escalation:** `test_emergency_scenario_escalates_in_order` checks severity transitions (WARNING -> HIGH -> CRITICAL)
  and that every alert carries a recommended action.
* **Bad input:** malformed scenario lines produce `ScenarioError: line N ...`, the CLI returns exit code 2 for a missing
  file, and garbage captions never crash the pipeline.

## Scalability test
`python -m drone_analyst bench --frames 100000` (results in `outputs/bench_100k.json`): ingest throughput, per-frame
latency percentiles, six representative query latencies, DB size, peak Python memory, and entities/window size
sampled at 25/50/75/100 % of the stream to show working memory stays flat. The automated version
(`test_scalability_smoke`) uses 3,000 frames with deliberately loose thresholds so it is not flaky.

## Bugs the tests/runs caught (kept as evidence)
1. `what was happening between 12:00 and 12:15` was answered as an *inventory* question - the "what was" intent pattern
   was too greedy. Fixed; covered by `test_time_scoped_search`.
2. Same question then returned no frames because the whole sentence was sent to full-text search together with
   the time window. Fixed: a bare time window means "all frames in the window".
3. Repeat `EXIT` sightings (Honda leaving the garage, then the gate) logged two departures. Fixed in the tracker;
   covered by `test_repeat_exit_sightings_do_not_inflate_visits_or_logs`.
4. The one-line summary led with a drone-battery alert instead of the intrusion. Fixed: property threats outrank
   drone-health alerts.
5. A 500-row default limit on `alerts()` would have under-counted alerts on large databases (found by review).

## What is *not* tested
* Real images / a real VLM (no image data used).
* Wall-clock real-time behaviour under network jitter (the `--speed` replay is a demo aid, not a load test).
* Accuracy of the parser on free-form captions it was never designed for.
