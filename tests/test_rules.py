"""Alert rules: positive cases, negative cases, thresholds, de-duplication."""
from drone_analyst.config import Config
from drone_analyst.models import Severity
from tests.conftest import run_lines


def alerts(results):
    return [a for r in results for a in r.alerts]


def by_rule(results, rule):
    return [a for a in alerts(results) if a.rule == rule]


# ------------------------------------------------------------------ loitering
def test_alert_triggered_at_midnight_loitering():
    _, res = run_lines([
        ("00:00:00", "Main Gate", "Person in dark hoodie standing at main gate"),
        ("00:00:30", "Main Gate", "Person in dark hoodie standing at main gate, not moving"),
        ("00:01:00", "Main Gate", "Person in dark hoodie loitering at main gate"),
    ])
    loiter = by_rule(res, "loitering")
    assert len(loiter) == 1
    assert loiter[0].ts.strftime("%H:%M") == "00:01"
    assert loiter[0].severity == Severity.HIGH
    assert loiter[0].message.startswith("Person (dark hoodie) loitering at Main Gate, 00:01")
    assert "audio deterrent" in loiter[0].recommendation


def test_no_loiter_alert_before_threshold():
    _, res = run_lines([
        ("00:00:00", "Main Gate", "Person in dark hoodie standing at main gate"),
        ("00:00:30", "Main Gate", "Person in dark hoodie standing at main gate"),
    ])
    assert not by_rule(res, "loitering")


def test_same_standing_person_is_ok_for_two_minutes_in_daytime():
    _, res = run_lines([
        ("14:00:00", "Front Door", "Person in blue jacket standing at front door"),
        ("14:01:00", "Front Door", "Person in blue jacket standing at front door"),
        ("14:02:00", "Front Door", "Person in blue jacket standing at front door"),
    ])
    assert not by_rule(res, "loitering")                        # day threshold is 300 s


def test_daytime_loiter_alert_after_five_minutes_is_warning_only():
    _, res = run_lines([(f"14:0{m}:00", "Front Door", "Person in blue jacket standing at front door")
                        for m in range(0, 6)])
    a = by_rule(res, "loitering")
    assert len(a) == 1 and a[0].severity == Severity.WARNING


def test_walking_person_never_counts_as_loitering():
    _, res = run_lines([(f"00:0{m}:00", "Main Gate", "Person in dark hoodie walking along main gate") for m in range(5)])
    assert not by_rule(res, "loitering")


def test_loiter_dwell_resets_after_a_long_gap():
    _, res = run_lines([
        ("00:00:00", "Main Gate", "Person in dark hoodie standing at main gate"),
        ("00:10:00", "Main Gate", "Person in dark hoodie standing at main gate"),   # 10-min gap
        ("00:10:30", "Main Gate", "Person in dark hoodie standing at main gate"),
    ])
    assert not by_rule(res, "loitering")


def test_alert_cooldown_prevents_flooding():
    rows = [(f"00:{m:02d}:{s}", "Main Gate", "Person in dark hoodie loitering at main gate")
            for m in range(0, 6) for s in ("00", "30")]
    _, res = run_lines(rows)
    assert len(by_rule(res, "loitering")) == 1                  # 6 minutes < 10-minute cooldown


# ------------------------------------------------------------------ after hours / known entities
def test_after_hours_person_flagged_but_not_at_noon():
    _, night = run_lines([("23:30:00", "Driveway", "Man in grey jacket walking along driveway")])
    _, noon = run_lines([("12:30:00", "Driveway", "Man in grey jacket walking along driveway")])
    assert len(by_rule(night, "after_hours_presence")) == 1
    assert not by_rule(noon, "after_hours_presence")


def test_known_vehicle_is_never_alerted():
    _, res = run_lines([
        ("23:30:00", "Main Gate", "Silver Honda Civic enters through main gate"),
        ("23:30:30", "Garage", "Silver Honda Civic parked at garage"),
    ])
    assert not alerts(res)


def test_unknown_vehicle_at_night_is_warning():
    _, res = run_lines([("02:00:00", "Driveway", "Red Toyota Camry parked at driveway")])
    a = by_rule(res, "after_hours_presence")
    assert len(a) == 1 and a[0].severity == Severity.WARNING


def test_night_window_boundaries():
    cfg = Config.load()
    from datetime import datetime
    assert cfg.is_night(datetime(2026, 1, 1, 22, 0)) and cfg.is_night(datetime(2026, 1, 1, 4, 59))
    assert not cfg.is_night(datetime(2026, 1, 1, 21, 59)) and not cfg.is_night(datetime(2026, 1, 1, 5, 0))


# ------------------------------------------------------------------ cross-frame memory
def test_vehicle_entered_twice_today():
    _, res = run_lines([
        ("12:00:00", "Garage", "Blue Ford F150 truck parked at garage"),
        ("12:20:00", "Main Gate", "Blue Ford F150 truck exits through main gate"),
        ("15:40:00", "Main Gate", "Blue Ford F150 truck enters through main gate"),
    ])
    a = by_rule(res, "repeat_visitor")
    assert len(a) == 1
    assert a[0].message == "Blue Ford F150 entered 2 times today (12:00, 15:40)"


def test_single_visit_is_not_a_repeat():
    _, res = run_lines([
        ("12:00:00", "Garage", "Blue Ford F150 truck parked at garage"),
        ("12:05:00", "Garage", "Blue Ford F150 truck parked at garage"),
        ("12:20:00", "Main Gate", "Blue Ford F150 truck exits through main gate"),
    ])
    assert not by_rule(res, "repeat_visitor")


def test_returning_flagged_person_is_escalated():
    _, res = run_lines([
        ("00:00:00", "Main Gate", "Person in dark hoodie standing at main gate"),
        ("00:01:00", "Main Gate", "Person in dark hoodie leaves"),
        ("22:30:00", "Perimeter Fence", "Person in dark hoodie approaching perimeter fence"),
    ])
    a = by_rule(res, "repeat_visitor")
    assert len(a) == 1 and "Previously flagged" in a[0].message and a[0].severity == Severity.HIGH


def test_returning_unflagged_daytime_person_is_not_escalated():
    _, res = run_lines([
        ("09:00:00", "Front Door", "Man in grey jacket carrying package to front door"),
        ("09:01:00", "Front Door", "Man in grey jacket leaves"),
        ("16:00:00", "Front Door", "Man in grey jacket carrying package to front door"),
    ])
    assert not by_rule(res, "repeat_visitor")


# ------------------------------------------------------------------ emergencies
def test_intrusion_is_critical_with_evidence_and_recommendation():
    _, res = run_lines([("14:00:00", "Perimeter Fence", "Person in black cap climbing over perimeter fence")])
    a = by_rule(res, "intrusion")
    assert a[0].severity == Severity.CRITICAL and "climbing" in a[0].message
    assert "police" in a[0].recommendation


def test_smoke_and_fire_critical():
    _, res = run_lines([("23:40:00", "Shed", "Smoke and flames visible at shed")])
    assert {a.entity_id for a in by_rule(res, "hazard")} == {"hazard:smoke", "hazard:fire"}
    assert all(a.severity == Severity.CRITICAL for a in by_rule(res, "hazard"))


def test_gate_left_open_needs_ten_minutes():
    _, short = run_lines([("19:00:00", "Main Gate", "Main gate is open"), ("19:05:00", "Main Gate", "Main gate still open")])
    _, long = run_lines([("19:00:00", "Main Gate", "Main gate is open"), ("19:05:00", "Main Gate", "Main gate still open"),
                         ("19:10:00", "Main Gate", "Main gate left open")])
    assert not by_rule(short, "gate_left_open") and len(by_rule(long, "gate_left_open")) == 1


def test_alert_fires_on_the_same_frame_that_triggers_it():
    _, res = run_lines([("14:00:00", "Driveway", "No activity"),
                        ("14:00:30", "Perimeter Fence", "Person climbing over perimeter fence")])
    assert not res[0].alerts and res[1].alerts            # zero-frame detection latency


# ------------------------------------------------------------------ telemetry
def test_battery_escalates_warning_then_critical():
    _, res = run_lines([
        ("10:00:00", "Driveway", "No activity", {"battery_pct": 25}),
        ("10:01:00", "Driveway", "No activity", {"battery_pct": 19}),
        ("10:02:00", "Driveway", "No activity", {"battery_pct": 9}),
    ])
    sev = [a.severity for a in by_rule(res, "low_battery")]
    assert sev == [Severity.WARNING, Severity.CRITICAL]


def test_altitude_geofence_gps():
    _, res = run_lines([
        ("10:00:00", "Driveway", "No activity", {"alt_m": 85}),
        ("10:10:00", "Driveway", "No activity", {"x_m": 200.0, "y_m": 0.0}),
        ("10:20:00", "Driveway", "No activity", {"gps_ok": False}),
    ])
    assert len(by_rule(res, "altitude_violation")) == 1
    assert len(by_rule(res, "geofence_breach")) == 1
    assert len(by_rule(res, "gps_lost")) == 1


def test_docked_drone_at_zero_altitude_is_not_a_violation():
    _, res = run_lines([("10:00:00", "Driveway", "No activity", {"alt_m": 0.0})])
    assert not by_rule(res, "altitude_violation")
