"""Frame-by-frame index: queryable by time, object, zone, text."""
from datetime import datetime
from pathlib import Path

from drone_analyst.index import FrameIndex, fts_query


def test_show_all_truck_events(demo):
    idx = demo[0].index
    hits = idx.search(kind="vehicle", subtype="truck")
    assert len(hits) == 7
    assert all("truck" in h.description.lower() for h in hits)


def test_text_search_uses_synonyms(demo):
    idx = demo[0].index
    assert {h.frame_id for h in idx.search("pickup")} == {h.frame_id for h in idx.search("truck")}
    assert idx.search("intruder")                       # 'intruder' -> person


def test_query_by_object_identity(demo):
    idx = demo[0].index
    hits = idx.search(entity="veh:silver-honda-civic")
    assert [h.hhmm() for h in hits] == ["06:45:00", "06:45:30", "17:30:00", "17:30:30"]


def test_query_by_time_range(demo):
    hits = demo[0].index.search(start=datetime(2026, 11, 26, 12, 0), end=datetime(2026, 11, 26, 13, 0))
    assert [h.hhmm() for h in hits] == ["12:00:00", "12:05:00", "12:10:00", "12:20:00"]


def test_time_of_day_window_wraps_midnight(demo):
    hits = demo[0].index.search(tod=("22:00", "05:00"))
    times = {h.hhmm()[:2] for h in hits}
    assert times == {"00", "03", "22", "23"}


def test_zone_and_activity_filters(demo):
    idx = demo[0].index
    assert [h.hhmm() for h in idx.search(zone="Garage", kind="vehicle")][0] == "06:45:00"
    assert idx.search(activity="intrusion")[0].hhmm() == "22:29:00"


def test_hits_carry_detections_and_telemetry(demo):
    h = demo[0].index.search(activity="intrusion")[0]
    assert h.detections[0]["entity_id"] == "person:dark-hoodie"
    assert h.telemetry["battery_pct"] == 100


def test_fts_query_builder_drops_stopwords_and_escapes():
    assert fts_query("show all truck events") == '"truck"'
    assert fts_query('"; DROP TABLE frames; --') == '"drop" OR "table"'     # quotes/semicolons can't inject
    assert fts_query("the of a") == ""


def test_empty_index_is_safe():
    idx = FrameIndex(":memory:")
    assert idx.search("truck") == [] and idx.entities() == [] and idx.alerts() == []
    assert idx.stats()["frames"] == 0


def test_persistence_round_trip(tmp_path, demo):
    from drone_analyst.config import Config
    from drone_analyst.pipeline import Pipeline
    from drone_analyst.scenario import load_scenario
    ROOT = Path(__file__).resolve().parent.parent
    path = tmp_path / "x.db"
    Pipeline(Config.load(), FrameIndex(path)).run(load_scenario(ROOT / "data" / "demo_day.txt"))
    reopened = FrameIndex(path)
    assert reopened.stats()["frames"] == 37 and len(reopened.search("truck")) == 7
