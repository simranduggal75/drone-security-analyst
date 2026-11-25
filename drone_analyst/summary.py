"""Bounded, deterministic summaries built from the index (video summary + LLM context).

These work on the SQLite index rather than on in-memory state, so a summary can be produced
at any time, for any time range, after the fact -- and the text handed to an LLM stays within
a fixed size no matter how long the video is.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime

from .index import FrameIndex
from .models import Severity


def _kind_counts(entities: list[dict]) -> Counter:
    return Counter(e["kind"] for e in entities)


def object_inventory(index: FrameIndex, kind: str | None = None) -> list[str]:
    lines = []
    for e in index.entities(kind=kind):
        if e["kind"] == "state":
            continue
        f, l = datetime.fromisoformat(e["first_seen"]), datetime.fromisoformat(e["last_seen"])
        tag = " (known/allow-listed)" if e["known"] else ""
        lines.append(f"{e['label']} [{e['kind']}] - {e['visits']} visit(s), {e['frames']} frame(s), "
                     f"first {f:%H:%M}, last {l:%H:%M}, last zone {e['last_zone']}{tag}")
    return lines


def one_line_summary(index: FrameIndex) -> str:
    st = index.stats()
    if not st["frames"]:
        return "No frames have been processed yet."
    ents = [e for e in index.entities() if e["kind"] != "state"]
    kc = _kind_counts(ents)
    alerts = index.alerts()
    crit = [a for a in alerts if a["severity"] == "critical"]
    f, l = datetime.fromisoformat(st["first_ts"]), datetime.fromisoformat(st["last_ts"])
    parts = []
    for k, word in (("vehicle", "vehicle"), ("person", "person"), ("animal", "animal"), ("hazard", "hazard")):
        if kc.get(k):
            n = kc[k]
            plural = {"person": "people"}.get(word, word + "s")
            parts.append(f"{n} {word if n == 1 else plural}")
    objs = ", ".join(parts) if parts else "no objects of interest"
    s = (f"From {f:%H:%M} to {l:%H:%M} the drone analysed {st['frames']} frames, saw {objs}, and raised "
         f"{len(alerts)} alert(s)")
    if crit:
        security = [a for a in crit if a["entity_id"] != "drone"]       # property threats outrank drone health
        top = (security or crit)[0]
        s += f" ({len(crit)} critical; most serious: {top['message'].split(': ')[0]})"
    repeats = [e for e in ents if e["kind"] == "vehicle" and e["visits"] >= 2 and not e["known"]]
    if repeats:
        s += "; unknown vehicle " + ", ".join(f"{e['label']} ({e['visits']} visits)" for e in repeats)
    return s + "."


def hourly_digest(index: FrameIndex) -> list[str]:
    rows = index.db.execute(
        "SELECT substr(ts,1,13) h, COUNT(*) n FROM frames GROUP BY h ORDER BY h").fetchall()
    ev = defaultdict(list)
    for e in index.events():
        if e["event_type"] in ("first_seen", "arrived", "activity"):
            ev[e["ts"][:13]].append(e["text"])
    al = Counter(a["ts"][:13] for a in index.alerts())
    out = []
    for r in rows:
        h = r["h"]
        bits = ev.get(h, [])
        line = f"{h[11:13]}:00 - {r['n']} frame(s), {al.get(h, 0)} alert(s)"
        if bits:
            line += "; " + "; ".join(bits[:3]) + (f"; +{len(bits) - 3} more" if len(bits) > 3 else "")
        out.append(line)
    return out


def day_summary(index: FrameIndex) -> str:
    lines = [one_line_summary(index), "", "Objects seen:"]
    lines += [f"  - {l}" for l in object_inventory(index)]
    alerts = sorted(index.alerts(), key=lambda a: (-Severity(a["severity"]).rank, a["ts"]))
    lines += ["", "Alerts (most severe first):"]
    lines += [f"  - [{a['severity'].upper()}] {a['message']}" for a in alerts] or ["  - none"]
    lines += ["", "Hour by hour:"] + [f"  {l}" for l in hourly_digest(index)]
    return "\n".join(lines)


def build_context_text(index: FrameIndex, recent: list[str] | None = None, max_chars: int = 6000) -> str:
    """Compact, size-bounded briefing for an LLM: summary + entities + alerts + latest frames."""
    core = [
        "SUMMARY: " + one_line_summary(index),
        "ENTITIES:\n" + "\n".join(object_inventory(index)),
        "ALERTS:\n" + "\n".join(f"[{a['severity']}] {a['message']}" for a in index.alerts()),
    ]
    if recent:
        core.append("MOST RECENT FRAMES:\n" + "\n".join(recent))
    text = "\n\n".join(core)
    budget = max_chars - len(text) - 20
    hourly: list[str] = []
    for line in hourly_digest(index):               # hourly digest is the first thing to be squeezed
        if budget - len(line) - 1 < 0:
            hourly.append("...[older hours omitted]")
            break
        hourly.append(line)
        budget -= len(line) + 1
    text += "\n\nHOURLY:\n" + "\n".join(hourly)
    if len(text) > max_chars:                       # core alone exceeds budget: hard cap
        text = text[: max_chars - 40].rstrip() + "\n...[truncated to fit context budget]"
    return text
