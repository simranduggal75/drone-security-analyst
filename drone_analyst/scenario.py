"""Scenario files: the human-readable simulated telemetry + video-frame format.

    # date: 2026-11-26
    HH:MM[:SS] | Location | k=v k=v ... | free-text frame description

* The first column is the capture time, the second is the zone the drone is observing.
* The third column holds optional telemetry overrides (alt, bat, spd, pos=x,y, gps=0/1).
  Values carry forward from the previous frame, as real telemetry would.
* The last column is the simulated VLM caption.  Use ';' to separate independent clauses.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, Iterator

from .models import Frame, Telemetry

_DATE = re.compile(r"^#\s*date:\s*(\d{4}-\d{2}-\d{2})\s*$", re.I)


class ScenarioError(ValueError):
    pass


def _parse_time(s: str) -> tuple[int, int, int]:
    parts = s.strip().split(":")
    if len(parts) not in (2, 3) or not all(p.isdigit() for p in parts):
        raise ValueError(f"bad time {s!r}")
    h, m = int(parts[0]), int(parts[1])
    sec = int(parts[2]) if len(parts) == 3 else 0
    if not (0 <= h < 24 and 0 <= m < 60 and 0 <= sec < 60):
        raise ValueError(f"time out of range {s!r}")
    return h, m, sec


def _apply_kv(base: dict, spec: str) -> dict:
    out = dict(base)
    for tok in spec.split():
        if tok == "-":
            continue
        if "=" not in tok:
            raise ValueError(f"telemetry token {tok!r} is not key=value")
        k, v = tok.split("=", 1)
        k = k.lower()
        if k == "alt":
            out["alt_m"] = float(v)
        elif k in ("bat", "battery"):
            out["battery_pct"] = float(v)
        elif k in ("spd", "speed"):
            out["speed_mps"] = float(v)
        elif k == "pos":
            x, y = v.split(",")
            out["x_m"], out["y_m"] = float(x), float(y)
        elif k == "gps":
            out["gps_ok"] = v not in ("0", "false", "no")
        else:
            raise ValueError(f"unknown telemetry key {k!r}")
    return out


def parse_scenario(lines: Iterable[str], default_date: date | None = None, first_frame_id: int = 1) -> Iterator[Frame]:
    day = default_date or date(2026, 11, 26)
    state = {"alt_m": 30.0, "battery_pct": 100.0, "speed_mps": 0.0, "x_m": None, "y_m": None, "gps_ok": True}
    fid = first_frame_id
    for n, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line:
            continue
        m = _DATE.match(line)
        if m:
            day = date.fromisoformat(m.group(1))
            continue
        if line.startswith("#"):
            continue
        cols = [c.strip() for c in line.split("|", 3)]
        if len(cols) != 4:
            raise ScenarioError(f"line {n}: expected 'time | location | telemetry | description', got {line!r}")
        try:
            h, mi, s = _parse_time(cols[0])
            state = _apply_kv(state, cols[2])
        except ValueError as e:
            raise ScenarioError(f"line {n}: {e}") from e
        if not cols[1]:
            raise ScenarioError(f"line {n}: empty location")
        ts = datetime(day.year, day.month, day.day, h, mi, s)
        tel = Telemetry(ts=ts, location=cols[1], **state)
        yield Frame(frame_id=fid, ts=ts, telemetry=tel, description=cols[3])
        fid += 1


def load_scenario(path: str | Path, default_date: date | None = None) -> list[Frame]:
    with open(path, encoding="utf-8") as f:
        return list(parse_scenario(f, default_date))


def frame_to_line(fr: Frame) -> str:
    t = fr.telemetry
    kv = f"alt={t.alt_m:g} bat={t.battery_pct:g} spd={t.speed_mps:g}"
    if t.x_m is not None:
        kv += f" pos={t.x_m:g},{t.y_m:g}"
    if not t.gps_ok:
        kv += " gps=0"
    return f"{fr.ts:%H:%M:%S} | {t.location} | {kv} | {fr.description}"
