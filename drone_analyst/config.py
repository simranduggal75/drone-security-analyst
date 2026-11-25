"""Configuration loading. Everything tunable lives in config/default.json."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path
from typing import Optional

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "default.json"


def _parse_hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


@dataclass
class Config:
    property_name: str = "Property"
    night_start: time = time(22, 0)
    night_end: time = time(5, 0)
    loiter_seconds_night: int = 60
    loiter_seconds_day: int = 300
    loiter_max_frame_gap_seconds: int = 180
    visit_gap_seconds: int = 900
    repeat_visit_threshold: int = 2
    gate_open_seconds: int = 600
    cooldowns: dict = field(default_factory=dict)
    battery_warning_pct: float = 20
    battery_critical_pct: float = 10
    min_alt_m: float = 5
    max_alt_m: float = 60
    geofence_radius_m: float = 150
    known_entities: set = field(default_factory=set)
    known_plates: set = field(default_factory=set)
    window_size: int = 20

    def is_night(self, ts: datetime) -> bool:
        t = ts.time()
        if self.night_start <= self.night_end:
            return self.night_start <= t < self.night_end
        return t >= self.night_start or t < self.night_end  # window wraps midnight

    def cooldown(self, rule: str) -> int:
        return int(self.cooldowns.get(rule, 600))

    def is_known(self, entity_id: str, plate: str = "") -> bool:
        return entity_id in self.known_entities or (bool(plate) and plate.upper() in self.known_plates)

    @classmethod
    def load(cls, path: Optional[str | Path] = None) -> "Config":
        p = Path(path) if path else DEFAULT_CONFIG_PATH
        raw = json.loads(p.read_text(encoding="utf-8"))
        lim = raw.get("telemetry_limits", {})
        return cls(
            property_name=raw.get("property_name", "Property"),
            night_start=_parse_hhmm(raw.get("night", {}).get("start", "22:00")),
            night_end=_parse_hhmm(raw.get("night", {}).get("end", "05:00")),
            loiter_seconds_night=raw.get("loiter_seconds_night", 60),
            loiter_seconds_day=raw.get("loiter_seconds_day", 300),
            loiter_max_frame_gap_seconds=raw.get("loiter_max_frame_gap_seconds", 180),
            visit_gap_seconds=raw.get("visit_gap_seconds", 900),
            repeat_visit_threshold=raw.get("repeat_visit_threshold", 2),
            gate_open_seconds=raw.get("gate_open_seconds", 600),
            cooldowns=raw.get("alert_cooldown_seconds", {}),
            battery_warning_pct=lim.get("battery_warning_pct", 20),
            battery_critical_pct=lim.get("battery_critical_pct", 10),
            min_alt_m=lim.get("min_alt_m", 5),
            max_alt_m=lim.get("max_alt_m", 60),
            geofence_radius_m=lim.get("geofence_radius_m", 150),
            known_entities=set(raw.get("known_entities", [])),
            known_plates={p.upper() for p in raw.get("known_plates", [])},
            window_size=raw.get("window_size", 20),
        )
