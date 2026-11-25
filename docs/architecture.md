# Architecture

![architecture](figures/architecture.png)

![per-frame flow](figures/flowchart.png)

## Data flow in one paragraph
A telemetry+frame pair enters `Pipeline.process()`. **Perception** turns the caption into `Detection`s (kind, label,
stable entity id, activity, zone). The **context manager** updates the per-entity memory (new visit? returned?
moved? left? dwell time) and emits log `Event`s. The **rule engine** evaluates every rule against the frame, the
events and the entity states, applies cooldowns, and returns `Alert`s with recommended actions. Everything is
written to the **SQLite index**. The **agent**, **summaries** and **CLI** read only from the index, so they work
after the fact and on any time range.

## Components and why they look like this
| Component | Responsibility | Key choice |
|---|---|---|
| `perception.py` | caption -> detections | Deterministic lexicon parser so tests are exact; `Analyzer` protocol = VLM plug-in point |
| `context.py` | entity memory + rolling window | State per *entity*, not per frame -> constant memory; visit = new sighting after exit or 15-min absence |
| `rules.py` | alerts | Plain functions over a `RuleContext`; thresholds from JSON; cooldown per (rule, entity, severity); "flagged" memory for cross-frame escalation |
| `index.py` | frame-by-frame index | SQLite + FTS5; structured columns for exact filters, FTS5 BM25 for text; synonym expansion at query time |
| `summary.py` | summaries / LLM context | Built from SQL aggregates, so summary cost doesn't depend on video length; hard size cap |
| `agent.py` | follow-up Q&A | Intent planner + typed index tools; answers cite times/frame ids; pronoun carry-over |
| `pipeline.py` | orchestration | Single `process(frame)` entry point -> same code for batch and live streaming |

## Storage schema (SQLite)
```
frames(frame_id PK, ts, ts_epoch, tod_s, zone, description, alt_m, battery_pct, speed_mps, x_m, y_m, gps_ok, image_path)
detections(id, frame_id FK, kind, subtype, label, entity_id, activity, zone, color, make, model, plate, attrs)
entities(entity_id PK, label, kind, subtype, first_seen, last_seen, frames, visits, last_zone, known)
events(id, ts, frame_id, event_type, entity_id, label, kind, zone, activity, text, visit_no)
alerts(id, ts, severity, rule, zone, entity_id, message, frame_ids, recommendation)
frames_fts  -- FTS5 (porter stemmer) over caption + labels + synonyms, rowid = frame_id
```
Indexes on `ts_epoch`, `tod_s` (time-of-day, supports windows that wrap midnight), `entity_id`, `(kind, subtype)`.

## Alternatives considered
| Option | Why not (for this prototype) |
|---|---|
| Vector DB (FAISS/Chroma) on CLIP embeddings | Needs real images and a model download; adds a dependency without helping on text captions. Kept as the upgrade path: store an embedding per frame next to `frames_fts` and fuse rankings. |
| LangChain agent + hosted LLM | Needs a paid API key; non-deterministic tests. The planner/tool split means an LLM can replace the planner later. |
| Postgres / Elasticsearch | Operational overhead with no benefit at prototype scale; SQLite handled 100k frames comfortably. |
| Rolling-summary memory only | Loses exact facts ("12:00 and 15:40"); chosen design keeps exact facts in the index and uses summaries only for compact prompts. |

## Scaling path
1. 1 drone, 1 property (this prototype): single process + SQLite file.
2. Many properties: one DB per property (natural partition) or Postgres + `tsvector`; ingest workers per drone.
3. Real video: add a frame sampler + VLM stage in front of `Analyzer`; run VLM asynchronously, keep rules on the hot path.
4. Alert delivery: add a notifier subscriber to `Pipeline.run(on_result=...)` (SMS / push / webhook).
