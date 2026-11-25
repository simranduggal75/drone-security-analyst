"""The streaming pipeline: telemetry + frame in, structured log / alerts / index rows out."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

from .config import Config
from .context import ContextManager
from .index import FrameIndex
from .models import Alert, Detection, Event, Frame
from .perception import Analyzer, TextAnalyzer
from .rules import RuleEngine


@dataclass
class FrameResult:
    frame: Frame
    detections: list[Detection]
    events: list[Event]
    alerts: list[Alert]
    latency_ms: float
    late: bool = False          # frame arrived out of order: indexed but not tracked / not rule-checked


@dataclass
class RunStats:
    frames: int = 0
    events: int = 0
    alerts: int = 0
    late_frames: int = 0
    seconds: float = 0.0
    latencies_ms: list[float] = field(default_factory=list)

    @property
    def fps(self) -> float:
        return self.frames / self.seconds if self.seconds else 0.0

    def pct(self, p: float) -> float:
        if not self.latencies_ms:
            return 0.0
        xs = sorted(self.latencies_ms)
        return xs[min(len(xs) - 1, int(p / 100 * len(xs)))]


def format_event(e: Event) -> str:
    return e.text


def format_alert(a: Alert) -> str:
    return f"[{a.severity.value.upper()}] {a.message}"


class Pipeline:
    def __init__(self, cfg: Optional[Config] = None, index: Optional[FrameIndex] = None,
                 analyzer: Optional[Analyzer] = None, commit_every: int = 500,
                 keep_latencies: bool = True):
        self.cfg = cfg or Config.load()
        self.index = index or FrameIndex(":memory:")
        self.analyzer = analyzer or TextAnalyzer()
        self.context = ContextManager(self.cfg)
        self.rules = RuleEngine(self.cfg)
        self.commit_every = commit_every
        self.keep_latencies = keep_latencies
        self._last_ts = None
        self._n = 0

    def process(self, frame: Frame) -> FrameResult:
        t0 = time.perf_counter()
        dets = self.analyzer.analyze(frame)
        late = self._last_ts is not None and frame.ts < self._last_ts
        events: list[Event] = []
        alerts: list[Alert] = []
        if not late:
            self._last_ts = frame.ts
            events = self.context.observe(frame, dets)
            alerts = self.rules.evaluate(frame, dets, events, self.context.tracker.states)
        self.index.add_frame(frame, dets)
        for e in events:
            self.index.add_event(e)
        for a in alerts:
            self.index.add_alert(a)
        if not late:
            for eid in {d.entity_id for d in dets}:
                self.index.upsert_entity(self.context.tracker.states[eid].to_row())
        self._n += 1
        if self._n % self.commit_every == 0:
            self.index.commit()
        return FrameResult(frame, dets, events, alerts, (time.perf_counter() - t0) * 1000, late)

    def run(self, frames: Iterable[Frame], on_result: Optional[Callable[[FrameResult], None]] = None) -> RunStats:
        stats = RunStats()
        t0 = time.perf_counter()
        for fr in frames:
            res = self.process(fr)
            stats.frames += 1
            stats.events += len(res.events)
            stats.alerts += len(res.alerts)
            stats.late_frames += int(res.late)
            if self.keep_latencies:
                stats.latencies_ms.append(res.latency_ms)
            if on_result:
                on_result(res)
        self.index.commit()
        stats.seconds = time.perf_counter() - t0
        return stats
