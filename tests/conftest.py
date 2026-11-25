import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from drone_analyst.agent import SecurityAgent          # noqa: E402
from drone_analyst.config import Config                # noqa: E402
from drone_analyst.index import FrameIndex             # noqa: E402
from drone_analyst.models import Frame, Telemetry      # noqa: E402
from drone_analyst.pipeline import Pipeline            # noqa: E402
from drone_analyst.scenario import load_scenario       # noqa: E402


def make_frame(fid, hhmmss, zone, desc, day="2026-11-26", **tel):
    ts = datetime.fromisoformat(f"{day}T{hhmmss if hhmmss.count(':') == 2 else hhmmss + ':00'}")
    return Frame(fid, ts, Telemetry(ts=ts, location=zone, **tel), desc)


def run_lines(lines, cfg=None):
    """Run (time, zone, description[, telemetry]) tuples through a fresh pipeline; return (pipeline, results)."""
    pipe = Pipeline(cfg or Config.load())
    results = []
    for i, row in enumerate(lines, 1):
        t, zone, desc, *rest = row
        results.append(pipe.process(make_frame(i, t, zone, desc, **(rest[0] if rest else {}))))
    return pipe, results


@pytest.fixture(scope="session")
def demo():
    """The full demo day, processed once."""
    pipe = Pipeline(Config.load())
    results = [pipe.process(f) for f in load_scenario(ROOT / "data" / "demo_day.txt")]
    return pipe, results


@pytest.fixture()
def agent(demo):
    return SecurityAgent(demo[0].index)
