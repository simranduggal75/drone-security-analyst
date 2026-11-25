"""End-to-end, dynamic-input, emergency, scenario-parsing and scalability smoke tests."""
from datetime import datetime
from pathlib import Path

import pytest

from drone_analyst.bench import run_bench
from drone_analyst.config import Config
from drone_analyst.pipeline import Pipeline
from drone_analyst.scenario import ScenarioError, load_scenario, parse_scenario
from drone_analyst.simulator import random_stream
from tests.conftest import ROOT, make_frame


# ------------------------------------------------------------------ expected sample output (assignment)
def test_sample_output_log_alert_and_queryable_index(demo):
    pipe, results = demo
    log = [e.text for r in results for e in r.events]
    alerts = [a.message for r in results for a in r.alerts]
    assert "Blue Ford F150 spotted at Garage, 12:00" in log                           # Logs
    assert any(m.startswith("Person (dark hoodie) loitering at Main Gate, 00:01") for m in alerts)  # Alert
    assert len(pipe.index.search(kind="vehicle", subtype="truck")) == 7              # Indexed frames


def test_demo_alert_inventory(demo):
    rules = sorted({a.rule for r in demo[1] for a in r.alerts})
    assert rules == ["after_hours_presence", "altitude_violation", "gate_left_open", "geofence_breach",
                     "gps_lost", "hazard", "intrusion", "loitering", "low_battery", "repeat_visitor",
                     "suspicious_behaviour"]
    assert [r.frame.frame_id for r in demo[1]] == list(range(1, 38))


# ------------------------------------------------------------------ emergency response
def test_emergency_scenario_escalates_in_order():
    pipe = Pipeline(Config.load())
    results = [pipe.process(f) for f in load_scenario(ROOT / "data" / "emergency.txt")]
    fired = [(r.frame.ts.strftime("%H:%M:%S"), a.rule, a.severity.value) for r in results for a in r.alerts]
    assert ("02:00:00", "after_hours_presence", "warning") in fired
    assert ("02:00:30", "suspicious_behaviour", "high") in fired
    assert ("02:01:30", "intrusion", "critical") in fired                              # forcing the door
    assert ("02:02:00", "hazard", "critical") in fired
    assert ("02:00:30", "low_battery", "warning") in fired and ("02:01:30", "low_battery", "critical") in fired
    # every alert carries an action for the operator
    assert all(a.recommendation for r in results for a in r.alerts)


# ------------------------------------------------------------------ dynamic / hostile input
def test_out_of_order_frame_is_indexed_but_not_tracked():
    pipe = Pipeline(Config.load())
    pipe.process(make_frame(1, "12:00:00", "Garage", "Blue Ford F150 truck parked at garage"))
    late = pipe.process(make_frame(2, "11:00:00", "Garage", "Person climbing over perimeter fence"))
    assert late.late and not late.alerts and not late.events
    assert pipe.index.get_frame(2) is not None


def test_streaming_matches_batch_processing():
    frames = load_scenario(ROOT / "data" / "demo_day.txt")
    a, b = Pipeline(Config.load()), Pipeline(Config.load())
    a.run(frames)
    for f in load_scenario(ROOT / "data" / "demo_day.txt"):
        b.process(f)
    msgs = lambda p: [x["message"] for x in p.index.alerts()]
    assert msgs(a) == msgs(b) and len(msgs(a)) == 15


def test_garbage_descriptions_do_not_crash():
    pipe = Pipeline(Config.load())
    for i, d in enumerate(["", "   ", "???", "\"; DROP TABLE frames; --", "x" * 5000, "ÿ漢字 ☃"], 1):
        pipe.process(make_frame(i, f"10:00:{i:02d}", "Garage", d))
    assert pipe.index.stats()["frames"] == 6


def test_scenario_errors_name_the_line():
    with pytest.raises(ScenarioError, match="line 2"):
        list(parse_scenario(["# ok", "12:00 | Garage | only three columns"]))
    with pytest.raises(ScenarioError, match="line 1"):
        list(parse_scenario(["25:99 | Garage | - | x"]))
    with pytest.raises(ScenarioError, match="unknown telemetry key"):
        list(parse_scenario(["12:00 | Garage | wings=2 | x"]))


def test_telemetry_carries_forward():
    f = list(parse_scenario(["# date: 2026-02-03", "10:00 | A | alt=40 bat=80 | x", "10:01 | A | - | y"]))
    assert f[1].telemetry.alt_m == 40 and f[1].telemetry.battery_pct == 80
    assert f[1].ts == datetime(2026, 2, 3, 10, 1)


def test_cli_end_to_end(tmp_path, capsys):
    from drone_analyst.cli import main
    db = tmp_path / "t.db"
    assert main(["run", str(ROOT / "data" / "demo_day.txt"), "--db", str(db), "--quiet"]) == 0
    out = capsys.readouterr().out
    assert "Processed 37 frames" in out and "15 alerts" in out and "ALERT" in out
    assert main(["run", str(tmp_path / "missing.txt"), "--db", str(db)]) == 2          # bad input -> clean error
    assert main(["ask", "--db", str(db), "show", "all", "truck", "events"]) == 0
    assert "7 matching frame(s)" in capsys.readouterr().out
    assert main(["query", "--db", str(db), "--object", "truck", "--when", "between 15:00 and 16:00"]) == 0
    assert "3 frame(s)" in capsys.readouterr().out


def test_vlm_adapter_plugs_in_without_touching_downstream_code():
    """A real VLM only has to provide image -> caption; tracking, rules and index are unchanged."""
    from drone_analyst.models import Frame, Telemetry
    from drone_analyst.perception import CaptionAnalyzer
    captions = {"gate.jpg": "Person in dark hoodie loitering at main gate"}
    pipe = Pipeline(Config.load(), analyzer=CaptionAnalyzer(lambda path: captions[path]))
    for i, t in enumerate(["00:00:00", "00:00:30", "00:01:00"], 1):
        ts = datetime.fromisoformat(f"2026-11-26T{t}")
        res = pipe.process(Frame(i, ts, Telemetry(ts, "Main Gate"), description="", image_path="gate.jpg"))
    assert [a.rule for a in res.alerts] == ["loitering"]
    assert pipe.index.get_frame(3).description == "Person in dark hoodie loitering at main gate"


# ------------------------------------------------------------------ scalability
def test_simulator_is_deterministic():
    a = [f.description for f in random_stream(200, seed=7)]
    b = [f.description for f in random_stream(200, seed=7)]
    assert a == b and a != [f.description for f in random_stream(200, seed=8)]


def test_scalability_smoke():
    r = run_bench(3000)
    assert r["ingest_fps"] > 100                                                    # very conservative floor
    assert r["tracked_entities"] < 40                                               # memory ~ entities, not frames
    assert all(ms < 250 for ms in r["query_median_ms"].values())
    assert r["index_rows"]["frames"] == 3000
