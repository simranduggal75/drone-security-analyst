"""Core data structures shared by every stage of the pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class Activity(str, Enum):
    """Normalised activity vocabulary. Free text is mapped onto this by the perception layer."""

    NONE = "none"
    ENTER = "enter"
    EXIT = "exit"
    PARKED = "parked"
    STATIONARY = "stationary"
    LOITER = "loiter"
    MOVING = "moving"
    CARRYING = "carrying"
    SUSPICIOUS = "suspicious"
    INTRUSION = "intrusion"


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    HIGH = "high"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return ["info", "warning", "high", "critical"].index(self.value)


@dataclass(frozen=True)
class Telemetry:
    ts: datetime
    location: str                    # named zone the drone is observing
    alt_m: float = 30.0
    battery_pct: float = 100.0
    speed_mps: float = 0.0
    x_m: Optional[float] = None      # metres east of the dock
    y_m: Optional[float] = None      # metres north of the dock
    gps_ok: bool = True


@dataclass
class Frame:
    frame_id: int
    ts: datetime
    telemetry: Telemetry
    description: str                 # simulated VLM caption (or real caption for image frames)
    image_path: Optional[str] = None


@dataclass
class Detection:
    kind: str                        # person | vehicle | animal | hazard | state
    label: str                       # human readable, e.g. "Blue Ford F150"
    entity_id: str                   # stable identity used for cross-frame tracking
    subtype: str = ""                # truck, car, van, fox, smoke, ...
    activity: Activity = Activity.NONE
    zone: str = ""
    color: str = ""
    make: str = ""
    model: str = ""
    plate: str = ""
    clause: str = ""                 # source text fragment, kept for explainability
    attrs: dict = field(default_factory=dict)


@dataclass
class Event:
    ts: datetime
    frame_id: int
    event_type: str                  # first_seen | arrived | departed | moved | activity
    entity_id: str
    label: str
    kind: str
    zone: str
    activity: str
    text: str
    visit_no: int = 1


@dataclass
class Alert:
    ts: datetime
    severity: Severity
    rule: str
    zone: str
    message: str
    entity_id: str = ""
    frame_ids: list[int] = field(default_factory=list)
    recommendation: str = ""

    def hhmm(self) -> str:
        return self.ts.strftime("%H:%M")


def hhmm(ts: datetime) -> str:
    return ts.strftime("%H:%M")
