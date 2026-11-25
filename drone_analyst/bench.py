"""Scalability benchmark: ingest N synthetic frames, then time representative queries."""
from __future__ import annotations

import json
import os
import tempfile
import time
import tracemalloc
from datetime import datetime, timedelta
from pathlib import Path

from .config import Config
from .index import FrameIndex
from .pipeline import Pipeline
from .simulator import random_stream
from . import summary


def _timeit(fn, repeat: int = 5) -> float:
    best = []
    for _ in range(repeat):
        t0 = time.perf_counter()
        fn()
        best.append((time.perf_counter() - t0) * 1000)
    best.sort()
    return best[len(best) // 2]                      # median ms


def run_bench(n_frames: int, seed: int = 0, db_path: str | None = None) -> dict:
    tmp = None
    if db_path is None:
        tmp = tempfile.mkdtemp()
        db_path = os.path.join(tmp, "bench.db")
    Path(db_path).unlink(missing_ok=True)
    idx = FrameIndex(db_path)
    pipe = Pipeline(Config.load(), idx, commit_every=1000)
    tracemalloc.start()
    checkpoints = []
    step = max(n_frames // 4, 1)

    t0 = time.perf_counter()
    stats = pipe.run(_with_checkpoints(random_stream(n_frames, seed), step, pipe, checkpoints))
    wall = time.perf_counter() - t0
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    first = _first_ts(idx)
    queries = {
        "text 'truck' (FTS5, limit 200)": lambda: idx.search("truck", limit=200),
        "kind=person AND night window": lambda: idx.search(kind="person", tod=("22:00", "05:00"), limit=200),
        "single entity history": lambda: idx.search(entity="veh:blue-ford-f150", limit=200),
        "time range (one hour)": lambda: idx.search(start=first, end=first + timedelta(hours=1), limit=200),
        "list all alerts (~12k rows)": lambda: idx.alerts(),
        "one-line video summary": lambda: summary.one_line_summary(idx),
    }
    qres = {name: round(_timeit(fn), 2) for name, fn in queries.items()}

    stats_idx = idx.stats()
    size_mb = os.path.getsize(db_path) / 1e6
    out = {
        "frames": n_frames,
        "ingest_seconds": round(wall, 2),
        "ingest_fps": round(stats.fps, 1),
        "latency_ms_p50": round(stats.pct(50), 3),
        "latency_ms_p95": round(stats.pct(95), 3),
        "latency_ms_p99": round(stats.pct(99), 3),
        "alerts_raised": stats.alerts,
        "events_logged": stats.events,
        "tracked_entities": len(pipe.context.tracker.states),
        "db_size_mb": round(size_mb, 1),
        "python_peak_mb": round(peak / 1e6, 1),
        "tracker_entities_at_checkpoints": checkpoints,
        "query_median_ms": qres,
        "index_rows": stats_idx,
    }
    idx.close()
    return out


def _first_ts(idx: FrameIndex) -> datetime:
    return datetime.fromisoformat(idx.stats()["first_ts"])


def _with_checkpoints(frames, step: int, pipe: Pipeline, store: list):
    for i, fr in enumerate(frames, 1):
        yield fr
        if i % step == 0:
            store.append({"frames": i, "entities": len(pipe.context.tracker.states),
                          "window": len(pipe.context.window.buf)})


def main(n: int = 20000) -> None:
    print(json.dumps(run_bench(n), indent=2))
