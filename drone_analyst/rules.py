"""Predefined, explainable alert rules + de-duplication.

Each rule is a small function over a RuleContext and returns zero or more Alerts.  The
engine applies per-(rule, entity, severity) cooldowns so a person standing at the gate for
ten minutes raises one alert, not twenty, and keeps cross-frame memory ("flagged" entities)
so a later sighting can be judged against what happened earlier in the day.

Rules (all thresholds are in config/default.json):
  after_hours_presence   person/unknown vehicle on the property during night hours
  loitering              person stationary/loitering in one zone past a dwell threshold
  repeat_visitor         unknown vehicle entering N times/day; previously-flagged person returning
  intrusion              climbing / cutting / forcing  -> CRITICAL
  suspicious_behaviour   peering, trying door handles, crouching, hiding
  hazard                 smoke / fire / leak
  gate_left_open         gate/door open longer than a threshold
  low_battery, altitude_violation, geofence_breach, gps_lost   (drone telemetry)
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from .config import Config
from .context import EntityState
from .models import Activity, Alert, Detection, Event, Frame, Severity, hhmm

RECOMMENDATIONS = {
    "after_hours_presence": "Verify against the visitor/vendor schedule; if unexpected, send the drone for a closer pass and notify the on-call guard.",
    "loitering": "Dispatch security or trigger the audio deterrent at {zone}; keep the drone on station and save the clip from the first sighting.",
    "repeat_visitor": "Check whether this visitor is expected (contractor, delivery); if not, add to the watch list and review all earlier sightings.",
    "intrusion": "Treat as a break-in attempt: alert security and police dispatch now, keep the drone tracking the subject, preserve footage.",
    "suspicious_behaviour": "Escalate to the on-call guard, move the drone closer for identification, and prepare to escalate if behaviour continues.",
    "hazard": "Possible fire/hazard: notify the property owner and emergency services immediately; do not send people into the area.",
    "gate_left_open": "Ask the owner to close the gate remotely, or dispatch someone; check the footage for who left it open.",
    "low_battery": "Return the drone to the dock to charge; reschedule the remaining patrol legs.",
    "altitude_violation": "Command the drone back inside the permitted altitude band and review the flight plan.",
    "geofence_breach": "Command return-to-dock; investigate GPS drift or an incorrect waypoint.",
    "gps_lost": "Hold position or return-to-dock using visual navigation; inspect the GPS receiver after landing.",
}


@dataclass
class RuleContext:
    frame: Frame
    detections: list[Detection]
    events: list[Event]
    states: dict[str, EntityState]
    cfg: Config
    flagged: set[str]

    @property
    def ts(self) -> datetime:
        return self.frame.ts

    @property
    def night(self) -> bool:
        return self.cfg.is_night(self.frame.ts)


def _alert(ctx: RuleContext, rule: str, sev: Severity, zone: str, msg: str, entity: str = "") -> Alert:
    return Alert(ts=ctx.ts, severity=sev, rule=rule, zone=zone, message=msg, entity_id=entity,
                 frame_ids=[ctx.frame.frame_id],
                 recommendation=RECOMMENDATIONS.get(rule, "").format(zone=zone))


# ----------------------------------------------------------------------------- perception rules
def after_hours_presence(ctx: RuleContext) -> list[Alert]:
    if not ctx.night:
        return []
    out = []
    for d in ctx.detections:
        st = ctx.states[d.entity_id]
        if d.kind not in ("person", "vehicle") or st.known:
            continue
        sev = Severity.HIGH if d.kind == "person" else Severity.WARNING
        out.append(_alert(ctx, "after_hours_presence", sev, d.zone,
                          f"{d.label} detected at {d.zone} after hours, {hhmm(ctx.ts)}", d.entity_id))
    return out


def loitering(ctx: RuleContext) -> list[Alert]:
    out = []
    thr = ctx.cfg.loiter_seconds_night if ctx.night else ctx.cfg.loiter_seconds_day
    for d in ctx.detections:
        if d.kind != "person" or d.activity not in (Activity.LOITER, Activity.STATIONARY):
            continue
        st = ctx.states[d.entity_id]
        dwell = st.dwell_s(ctx.ts)
        if st.known or dwell < thr:
            continue
        sev = Severity.HIGH if ctx.night else Severity.WARNING
        out.append(_alert(ctx, "loitering", sev, d.zone,
                          f"{d.label} loitering at {d.zone}, {hhmm(ctx.ts)} "
                          f"({int(dwell)}s in place{', night' if ctx.night else ''})", d.entity_id))
    return out


def repeat_visitor(ctx: RuleContext) -> list[Alert]:
    out = []
    for e in ctx.events:
        if e.event_type != "arrived":
            continue
        st = ctx.states[e.entity_id]
        if st.known:
            continue
        times = ", ".join(hhmm(t) for t in st.visit_starts if t.date() == ctx.ts.date())
        if e.kind == "vehicle" and e.visit_no >= ctx.cfg.repeat_visit_threshold:
            sev = Severity.HIGH if e.visit_no >= 3 else Severity.WARNING
            out.append(_alert(ctx, "repeat_visitor", sev, e.zone,
                              f"{e.label} entered {e.visit_no} times today ({times})", e.entity_id))
        elif e.kind == "person" and e.entity_id in ctx.flagged:
            out.append(_alert(ctx, "repeat_visitor", Severity.HIGH, e.zone,
                              f"Previously flagged {e.label} has returned to {e.zone}, {hhmm(ctx.ts)} "
                              f"(visit {e.visit_no} today: {times})", e.entity_id))
    return out


def intrusion(ctx: RuleContext) -> list[Alert]:
    return [_alert(ctx, "intrusion", Severity.CRITICAL, d.zone,
                   f"Possible intrusion at {d.zone}, {hhmm(ctx.ts)}: \"{d.clause}\"", d.entity_id)
            for d in ctx.detections if d.activity == Activity.INTRUSION]


def suspicious_behaviour(ctx: RuleContext) -> list[Alert]:
    sev = Severity.HIGH if ctx.night else Severity.WARNING
    return [_alert(ctx, "suspicious_behaviour", sev, d.zone,
                   f"Suspicious behaviour at {d.zone}, {hhmm(ctx.ts)}: \"{d.clause}\"", d.entity_id)
            for d in ctx.detections if d.activity == Activity.SUSPICIOUS]


def hazard(ctx: RuleContext) -> list[Alert]:
    out = []
    for d in ctx.detections:
        if d.kind != "hazard":
            continue
        sev = Severity.HIGH if d.subtype == "leak" else Severity.CRITICAL
        out.append(_alert(ctx, "hazard", sev, d.zone,
                          f"{d.label} detected at {d.zone}, {hhmm(ctx.ts)}", d.entity_id))
    return out


def gate_left_open(ctx: RuleContext) -> list[Alert]:
    out = []
    for d in ctx.detections:
        if d.kind != "state" or d.subtype != "open":
            continue
        dwell = ctx.states[d.entity_id].dwell_s(ctx.ts)
        if dwell >= ctx.cfg.gate_open_seconds:
            sev = Severity.HIGH if ctx.night else Severity.WARNING
            out.append(_alert(ctx, "gate_left_open", sev, d.zone,
                              f"{d.zone} has been open for {int(dwell // 60)} min, {hhmm(ctx.ts)}", d.entity_id))
    return out


# ----------------------------------------------------------------------------- telemetry rules
def low_battery(ctx: RuleContext) -> list[Alert]:
    b, c = ctx.frame.telemetry.battery_pct, ctx.cfg
    if b <= c.battery_critical_pct:
        return [_alert(ctx, "low_battery", Severity.CRITICAL, ctx.frame.telemetry.location,
                       f"Drone battery critical ({b:g}%), {hhmm(ctx.ts)}", "drone")]
    if b < c.battery_warning_pct:
        return [_alert(ctx, "low_battery", Severity.WARNING, ctx.frame.telemetry.location,
                       f"Drone battery low ({b:g}%), {hhmm(ctx.ts)}", "drone")]
    return []


def altitude_violation(ctx: RuleContext) -> list[Alert]:
    t, c = ctx.frame.telemetry, ctx.cfg
    if t.alt_m > c.max_alt_m or (0.5 < t.alt_m < c.min_alt_m):
        return [_alert(ctx, "altitude_violation", Severity.WARNING, t.location,
                       f"Drone altitude {t.alt_m:g} m outside {c.min_alt_m:g}-{c.max_alt_m:g} m band, {hhmm(ctx.ts)}", "drone")]
    return []


def geofence_breach(ctx: RuleContext) -> list[Alert]:
    t = ctx.frame.telemetry
    if t.x_m is None or t.y_m is None:
        return []
    r = math.hypot(t.x_m, t.y_m)
    if r > ctx.cfg.geofence_radius_m:
        return [_alert(ctx, "geofence_breach", Severity.WARNING, t.location,
                       f"Drone {r:.0f} m from dock, outside {ctx.cfg.geofence_radius_m:g} m geofence, {hhmm(ctx.ts)}", "drone")]
    return []


def gps_lost(ctx: RuleContext) -> list[Alert]:
    t = ctx.frame.telemetry
    if not t.gps_ok:
        return [_alert(ctx, "gps_lost", Severity.WARNING, t.location, f"Drone GPS fix lost, {hhmm(ctx.ts)}", "drone")]
    return []


DEFAULT_RULES: list[Callable[[RuleContext], list[Alert]]] = [
    after_hours_presence, loitering, repeat_visitor, intrusion, suspicious_behaviour,
    hazard, gate_left_open, low_battery, altitude_violation, geofence_breach, gps_lost,
]


class RuleEngine:
    def __init__(self, cfg: Config, rules=None):
        self.cfg = cfg
        self.rules = list(rules or DEFAULT_RULES)
        self._last: dict[str, datetime] = {}
        self.flagged: set[str] = set()

    def evaluate(self, frame: Frame, detections: list[Detection], events: list[Event],
                 states: dict[str, EntityState]) -> list[Alert]:
        ctx = RuleContext(frame, detections, events, states, self.cfg, self.flagged)
        fired: list[Alert] = []
        for rule in self.rules:
            for a in rule(ctx):
                key = f"{a.rule}|{a.entity_id or a.zone}|{a.severity.value}"
                last = self._last.get(key)
                if last is not None and (a.ts - last).total_seconds() < self.cfg.cooldown(a.rule):
                    continue
                self._last[key] = a.ts
                fired.append(a)
        for a in fired:                                   # update cross-frame memory after the pass
            if a.entity_id and a.entity_id != "drone" and a.severity.rank >= Severity.HIGH.rank:
                self.flagged.add(a.entity_id)
        return fired
