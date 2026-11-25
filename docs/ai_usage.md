# How AI tools were used

## Tools
* **Claude Code** (desktop app, model Claude Sonnet 5.5) - the main pair-programmer for design, code, tests, docs and report.
* No other AI tools, and no hosted LLM API at runtime (the agent is planner/tool based, so the project runs with no key).

## What Claude Code did, stage by stage
| Stage | Prompted for | What it produced | What happened next |
|---|---|---|---|
| Understand | Read the assignment PDF | Requirement breakdown and a scoring-aware plan (30 % innovation, 25 % context/scalability) | Used to decide that memory/context and the index deserve the most effort |
| Architecture | "Propose a simple architecture" | Pipeline -> context -> rules -> SQLite/FTS5 -> agent; alternatives table (vector DB, LangChain, Postgres) | Accepted; chose SQLite+FTS5 over a vector DB because inputs are text and no model download is needed |
| Cross-domain (indexing) | Learn frame-by-frame indexing | Schema, FTS5 usage, synonym expansion, time-of-day windows that wrap midnight | Verified by index tests and a 100k-frame benchmark |
| Components | Generate perception parser, rule engine, tracker, agent, CLI | All modules in `drone_analyst/` | Run, reviewed and corrected (see below) |
| QA | Test cases for logs, midnight alert, emergencies, scalability | 85 pytest tests incl. negative and dynamic-input cases | Failures became bug fixes (see `docs/testing.md`) |
| Docs | README, spec, architecture, testing, report, demo script | These documents + figures generated from real outputs | Numbers in the report come from `outputs/` files |

## Where the AI was wrong and had to be corrected
Real issues from this build:
1. **Shell quoting bug.** A regex patch written through a shell heredoc silently turned `\b` into a backspace
   character, so hazards ("smoke", "flames") were not detected. Found by running the parser on sample captions;
   fixed by writing files with an editor tool instead of the shell.
2. **Over-greedy intent pattern** - "what was happening between 12:00 and 12:15" was classified as an inventory
   question. Caught by a test.
3. **Duplicate "left" log lines** for vehicles seen exiting twice - visible in the first end-to-end run, fixed in the tracker.
4. **Summary priority** - the first summary led with a drone-battery alert; reprioritised to property threats first.
5. **Two sloppy assertions** (`... or True`) in the first draft of the tests were replaced with real checks.

## Decisions that were mine, not the AI's
* Keep the project **free of paid dependencies**. I do not have an API key and chose not to buy one, so the planned
  optional Claude-powered agent was dropped and is listed as future work.
* Submit through a **private GitHub repository** with the evaluator added as contributor.

## Impact on workflow (honest estimate)
The AI removed most of the typing and boilerplate (parsers, schema, tests, charts, PDF layout). Its strongest
contribution was *breadth*: alternatives, edge cases and negative tests I would likely have skipped. Its weakest
point was confidence without verification - every claim that mattered was checked by running the code, and about
five issues surfaced that way.
