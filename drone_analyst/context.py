"""Context management: the agent's working memory across the whole video.

Three layers, each with a different horizon (this is how the agent "uses context throughout
the video" without keeping every frame in memory):

1. EntityTracker  - long-term memory.  One small EntityState per identity (vehicle, person,
                    animal ...) holding first/last seen, visit count per day, current zone and
                    dwell time.  Memory grows with *distinct entities*, not with frames.
2. RollingWindow  - short-term memory.  The last N frame digests (bounded deque).
3. The SQLite index (index.py) - episodic memory.  Every frame/event/alert, queried on demand;
                    summary.py condenses it into bounded prompts for an LLM.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from .config import Config
from .models import Activity, Detection, Event, Frame, hhmm

_NOTABLE_PHRASE = {
    Activity.LOITER: "loitering",
    Activity.SUSPICIOUS: "behaving suspiciously",
    Activity.INTRUSION: "attempting to breach the perimeter",
    Activity.CARRYING: "carrying items",
}


@dataclass
class EntityState:
    entity_id: str
    label: str
    kind: str
    subtype: str
    first_seen: datetime
    last_seen: datetime
    zone: str
    zone_since: datetime
    frames: int = 0
    visits: int = 0
    visits_by_date: dict = field(default_factory=dict)
    visit_starts: list = field(default_factory=list)
    active: bool = True
    last_activity: Activity = Activity.NONE
    known: bool = False

    def dwell_s(self, now: datetime) -> float:
        return (now - self.zone_since).total_seconds()

    def visits_on(self, ts: datetime) -> int:
        return self.visits_by_date.get(ts.date().isoformat(), 0)

    def to_row(self) -> dict:
        return {"entity_id": self.entity_id, "label": self.label, "kind": self.kind,
                "subtype": self.subtype, "first_seen": self.first_seen, "last_seen": self.last_seen,
                "frames": self.frames, "visits": self.visits, "zone": self.zone, "known": self.known}


class EntityTracker:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.states: dict[str, EntityState] = {}

    # ------------------------------------------------------------------
    def update(self, frame: Frame, detections: list[Detection]) -> list[Event]:
        events: list[Event] = []
        now = frame.ts
        for d in detections:
            st = self.states.get(d.entity_id)
            new_visit = False
            if st is None:
                st = EntityState(d.entity_id, d.label, d.kind, d.subtype, now, now, d.zone, now,
                                 known=self.cfg.is_known(d.entity_id, d.plate))
                self.states[d.entity_id] = st
                new_visit = True
            else:
                gap = (now - st.last_seen).total_seconds()
                cont_gap = (self.cfg.loiter_max_frame_gap_seconds if d.kind == "person"
                            else self.cfg.visit_gap_seconds)
                expired = gap > self.cfg.visit_gap_seconds
                if (not st.active or expired) and d.activity != Activity.EXIT:
                    new_visit = True            # an EXIT sighting closes a visit, never opens one
                if new_visit or gap > cont_gap or st.zone != d.zone:
                    prev_zone = st.zone
                    st.zone, st.zone_since = d.zone, now
                    if not new_visit and prev_zone != d.zone and st.active:
                        events.append(self._ev(frame, st, d, "moved",
                                               f"{st.label} moved from {prev_zone} to {d.zone}, {hhmm(now)}"))
            if new_visit:
                st.active = True
                st.visits += 1
                key = now.date().isoformat()
                st.visits_by_date[key] = st.visits_by_date.get(key, 0) + 1
                st.visit_starts.append(now)
                del st.visit_starts[:-50]          # bounded memory: keep only the latest 50 visits
                st.zone, st.zone_since = d.zone, now
                n = st.visits_by_date[key]
                if st.visits == 1:
                    events.append(self._ev(frame, st, d, "first_seen", self._seen_text(st, d), n))
                else:
                    events.append(self._ev(frame, st, d, "arrived",
                                           self._seen_text(st, d, returning=True, n=n), n))
            st.frames += 1
            st.last_seen = now
            if d.activity in _NOTABLE_PHRASE and d.activity != st.last_activity:
                events.append(self._ev(frame, st, d, "activity",
                                       f"{st.label} {_NOTABLE_PHRASE[d.activity]} at {d.zone}, {hhmm(now)}",
                                       st.visits_on(now)))
            if d.activity == Activity.EXIT and st.active:      # a repeat EXIT sighting is not a new departure
                st.active = False
                events.append(self._ev(frame, st, d, "departed", f"{st.label} left {d.zone}, {hhmm(now)}",
                                       st.visits_on(now)))
            st.last_activity = d.activity
        return events

    @staticmethod
    def _seen_text(st: EntityState, d: Detection, returning: bool = False, n: int = 1) -> str:
        t = hhmm(st.visit_starts[-1])
        if st.kind == "hazard":
            return f"{st.label} detected at {d.zone}, {t}"
        if st.kind == "state":
            return f"{d.zone} found open, {t}"
        if returning:
            return f"{st.label} returned to {d.zone}, {t} (visit #{n} today)"
        return f"{st.label} spotted at {d.zone}, {t}"

    @staticmethod
    def _ev(frame: Frame, st: EntityState, d: Detection, etype: str, text: str, n: int = 1) -> Event:
        return Event(ts=frame.ts, frame_id=frame.frame_id, event_type=etype, entity_id=st.entity_id,
                     label=st.label, kind=st.kind, zone=d.zone, activity=d.activity.value, text=text, visit_no=n)


class RollingWindow:
    """Bounded short-term memory: the last N frame digests."""

    def __init__(self, size: int = 20):
        self.buf: deque[tuple[int, datetime, str]] = deque(maxlen=size)

    def push(self, frame: Frame, detections: list[Detection]) -> None:
        if detections:
            digest = "; ".join(f"{d.label} {d.activity.value} @ {d.zone}" for d in detections)
        else:
            digest = "no objects of interest"
        self.buf.append((frame.frame_id, frame.ts, digest))

    def recent(self, n: Optional[int] = None) -> list[str]:
        items = list(self.buf)[-n:] if n else list(self.buf)
        return [f"[{ts:%H:%M:%S}] frame {fid}: {dg}" for fid, ts, dg in items]


class ContextManager:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.tracker = EntityTracker(cfg)
        self.window = RollingWindow(cfg.window_size)

    def observe(self, frame: Frame, detections: list[Detection]) -> list[Event]:
        events = self.tracker.update(frame, detections)
        self.window.push(frame, detections)
        return events
