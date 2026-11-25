"""Command-line interface.

  python -m drone_analyst run data/demo_day.txt --db outputs/demo.db      # process a scenario live
  python -m drone_analyst demo                                           # run + summary + sample Q&A
  python -m drone_analyst query --db outputs/demo.db --object truck      # query the frame index
  python -m drone_analyst ask   --db outputs/demo.db "how many times did the blue truck enter?"
  python -m drone_analyst chat  --db outputs/demo.db                     # interactive follow-ups
  python -m drone_analyst logs | alerts | summary --db outputs/demo.db
  python -m drone_analyst bench --frames 100000                          # scalability test
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .agent import SecurityAgent, parse_time_window
from .config import Config
from .index import FrameIndex
from .models import Severity
from .pipeline import FrameResult, Pipeline, format_alert
from .scenario import ScenarioError, load_scenario
from . import summary

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCENARIO = ROOT / "data" / "demo_day.txt"
DEFAULT_DB = ROOT / "outputs" / "demo.db"
_COLORS = {"info": "36", "warning": "33", "high": "91", "critical": "1;97;41"}


def _c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if sys.stdout.isatty() else text


def _print_result(res: FrameResult, quiet: bool) -> None:
    f, t = res.frame, res.frame.telemetry
    if not quiet:
        objs = ", ".join(f"{d.label} ({d.activity.value})" for d in res.detections) or "nothing of interest"
        print(_c(f"[{f.ts:%H:%M:%S}] frame {f.frame_id:<4} {t.location:<16} alt {t.alt_m:g}m bat {t.battery_pct:g}%", "2")
              + f"  | {objs}")
    for e in res.events:
        print(f"    LOG    {e.text}")
    for a in res.alerts:
        print("    " + _c("ALERT", _COLORS[a.severity.value]) + f"  {format_alert(a)}")
        if not quiet and a.recommendation:
            print(f"           -> {a.recommendation}")


def cmd_run(args) -> int:
    try:
        frames = load_scenario(args.scenario)
    except (OSError, ScenarioError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    db = Path(args.db)
    if db.exists() and not args.append:
        for suffix in ("", "-wal", "-shm"):
            Path(str(db) + suffix).unlink(missing_ok=True)
    pipe = Pipeline(Config.load(args.config), FrameIndex(db))
    last = {"ts": None}

    def on_result(res: FrameResult) -> None:
        if args.speed and last["ts"] is not None:
            time.sleep(min((res.frame.ts - last["ts"]).total_seconds() / args.speed, 1.0))
        last["ts"] = res.frame.ts
        _print_result(res, args.quiet)

    stats = pipe.run(frames, on_result)
    print(f"\nProcessed {stats.frames} frames in {stats.seconds:.2f}s "
          f"({stats.fps:.0f} fps, p95 {stats.pct(95):.2f} ms/frame): "
          f"{stats.events} log events, {stats.alerts} alerts. Index saved to {db}")
    return 0


def _open(args) -> FrameIndex:
    if not Path(args.db).exists():
        sys.exit(f"error: database {args.db} not found - run `python -m drone_analyst run` first")
    return FrameIndex(args.db)


def cmd_query(args) -> int:
    idx = _open(args)
    window = None
    if args.time_from or args.time_to:
        window = (args.time_from or "00:00", args.time_to or "23:59")
    elif args.when:
        window = parse_time_window(args.when)
    from .agent import KIND_WORDS, VEHICLE_WORDS, ANIMAL_WORDS
    kw = {}
    if args.object:
        o = args.object.lower()
        if o in VEHICLE_WORDS:
            kw = {"kind": "vehicle", "subtype": VEHICLE_WORDS[o]}
        elif o in KIND_WORDS:
            kw = {"kind": KIND_WORDS[o]}
        elif o in ANIMAL_WORDS:
            kw = {"kind": "animal", "subtype": o}
        else:
            args.text = (args.text + " " if args.text else "") + args.object
    hits = idx.search(args.text, zone=args.zone, activity=args.activity, tod=window, limit=args.limit, **kw)
    if not hits:
        print("no matching frames")
        return 0
    for h in hits:
        objs = ", ".join(f"{d['label']} [{d['activity']}]" for d in h.detections) or "-"
        print(f"{h.ts:%Y-%m-%d %H:%M:%S}  frame {h.frame_id:<5} {h.zone:<16} {objs}\n    \"{h.description}\"")
    print(f"\n{len(hits)} frame(s)")
    return 0


def cmd_ask(args) -> int:
    print(SecurityAgent(_open(args)).ask(" ".join(args.question)).text)
    return 0


def cmd_chat(args) -> int:
    agent = SecurityAgent(_open(args))
    print("Drone Security Analyst - ask about the video (blank line or 'quit' to exit).")
    while True:
        try:
            q = input("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not q or q.lower() in {"quit", "exit", "q"}:
            break
        print(agent.ask(q).text)
    return 0


def cmd_logs(args) -> int:
    for e in _open(args).events():
        print(e["text"])
    return 0


def cmd_alerts(args) -> int:
    idx = _open(args)
    sev = Severity(args.min_severity) if args.min_severity else None
    for a in idx.alerts(min_severity=sev):
        print(f"{a['ts'][11:16]} [{a['severity'].upper():8}] {a['message']}\n         -> {a['recommendation']}")
    return 0


def cmd_summary(args) -> int:
    idx = _open(args)
    print(summary.one_line_summary(idx) if args.one_line else summary.day_summary(idx))
    return 0


def cmd_bench(args) -> int:
    from .bench import run_bench
    res = run_bench(args.frames, seed=args.seed)
    print(json.dumps(res, indent=2))
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(res, indent=2), encoding="utf-8")
    return 0


DEMO_QUESTIONS = [
    "Summarize the video in one sentence",
    "What objects were in the video?",
    "Show all truck events",
    "How many times did the blue truck enter?",
    "Any alerts at night?",
    "What should we do about the critical alerts?",
]


def cmd_demo(args) -> int:
    args.scenario, args.db, args.quiet, args.speed, args.append, args.config = (
        str(DEFAULT_SCENARIO), str(DEFAULT_DB), args.quiet, args.speed, False, None)
    rc = cmd_run(args)
    if rc:
        return rc
    agent = SecurityAgent(FrameIndex(DEFAULT_DB))
    for q in DEMO_QUESTIONS:
        print(f"\nyou> {q}\n{agent.ask(q).text}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="drone_analyst", description="Drone Security Analyst Agent prototype")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="process a scenario file frame by frame")
    r.add_argument("scenario", nargs="?", default=str(DEFAULT_SCENARIO))
    r.add_argument("--db", default=str(DEFAULT_DB))
    r.add_argument("--config")
    r.add_argument("--speed", type=float, default=0, help="replay speed factor (0 = as fast as possible)")
    r.add_argument("--quiet", action="store_true", help="only print log lines and alerts")
    r.add_argument("--append", action="store_true", help="add to an existing database instead of replacing it")
    r.set_defaults(fn=cmd_run)

    d = sub.add_parser("demo", help="run the demo day, then ask sample questions")
    d.add_argument("--quiet", action="store_true")
    d.add_argument("--speed", type=float, default=0)
    d.set_defaults(fn=cmd_demo)

    q = sub.add_parser("query", help="query the frame index")
    q.add_argument("--db", default=str(DEFAULT_DB))
    q.add_argument("--text", help="free text, e.g. 'person hoodie'")
    q.add_argument("--object", help="truck | car | van | person | vehicle | fox ... (or free text)")
    q.add_argument("--zone")
    q.add_argument("--activity")
    q.add_argument("--from", dest="time_from", help="HH:MM")
    q.add_argument("--to", dest="time_to", help="HH:MM")
    q.add_argument("--when", help="natural phrase: 'at night', 'between 12:00 and 13:00'")
    q.add_argument("--limit", type=int, default=100)
    q.set_defaults(fn=cmd_query)

    a = sub.add_parser("ask", help="ask the agent a question")
    a.add_argument("--db", default=str(DEFAULT_DB))
    a.add_argument("question", nargs="+")
    a.set_defaults(fn=cmd_ask)

    c = sub.add_parser("chat", help="interactive follow-up questions")
    c.add_argument("--db", default=str(DEFAULT_DB))
    c.set_defaults(fn=cmd_chat)

    for name, fn in (("logs", cmd_logs), ("alerts", cmd_alerts), ("summary", cmd_summary)):
        s = sub.add_parser(name)
        s.add_argument("--db", default=str(DEFAULT_DB))
        if name == "alerts":
            s.add_argument("--min-severity", choices=[s.value for s in Severity])
        if name == "summary":
            s.add_argument("--one-line", action="store_true")
        s.set_defaults(fn=fn)

    b = sub.add_parser("bench", help="scalability benchmark on synthetic frames")
    b.add_argument("--frames", type=int, default=20000)
    b.add_argument("--seed", type=int, default=0)
    b.add_argument("--out", help="write the JSON result here")
    b.set_defaults(fn=cmd_bench)
    return p


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    return args.fn(args)
