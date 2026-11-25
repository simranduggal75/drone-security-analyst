"""Context management: entity memory, visit counting, bounded memory, summaries."""
from drone_analyst.config import Config
from drone_analyst.context import RollingWindow
from drone_analyst import summary
from tests.conftest import make_frame, run_lines


def test_log_line_matches_assignment_sample(demo):
    texts = [e["text"] for e in demo[0].index.events()]
    assert "Blue Ford F150 spotted at Garage, 12:00" in texts


def test_visit_counts_per_entity(demo):
    ents = {e["entity_id"]: e for e in demo[0].index.entities()}
    assert ents["veh:blue-ford-f150"]["visits"] == 2
    assert ents["veh:silver-honda-civic"]["visits"] == 2 and ents["veh:silver-honda-civic"]["known"] == 1
    assert ents["veh:white-amazon-van"]["visits"] == 1
    assert ents["person:dark-hoodie"]["visits"] == 2           # midnight + 22:28 tracked as the same identity


def test_frames_without_exit_inside_gap_are_one_visit():
    pipe, _ = run_lines([(f"12:{m:02d}:00", "Garage", "Blue Ford F150 truck parked at garage") for m in range(0, 50, 5)])
    assert pipe.context.tracker.states["veh:blue-ford-f150"].visits == 1


def test_long_absence_without_exit_starts_a_new_visit():
    pipe, _ = run_lines([
        ("08:00:00", "Garage", "Blue Ford F150 truck parked at garage"),
        ("11:00:00", "Garage", "Blue Ford F150 truck parked at garage"),     # 3 h later, > 15 min gap
    ])
    assert pipe.context.tracker.states["veh:blue-ford-f150"].visits == 2


def test_repeat_exit_sightings_do_not_inflate_visits_or_logs():
    pipe, res = run_lines([
        ("06:45:00", "Garage", "Silver Honda Civic exits garage"),
        ("06:45:30", "Main Gate", "Silver Honda Civic leaves through main gate"),
    ])
    assert pipe.context.tracker.states["veh:silver-honda-civic"].visits == 1
    assert [e.event_type for r in res for e in r.events].count("departed") == 1


def test_zone_changes_are_logged_as_moves():
    _, res = run_lines([
        ("12:00:00", "Main Gate", "Blue Ford F150 truck enters through main gate"),
        ("12:00:30", "Garage", "Blue Ford F150 truck parked at garage"),
    ])
    assert "Blue Ford F150 moved from Main Gate to Garage, 12:00" in [e.text for r in res for e in r.events]


def test_tracker_memory_depends_on_entities_not_frames():
    pipe, _ = run_lines([(f"12:{m // 60:02d}:{m % 60:02d}", "Garage", "Blue Ford F150 truck parked at garage")
                         for m in range(0, 3000, 5)])
    assert len(pipe.context.tracker.states) == 1
    assert len(pipe.context.window.buf) <= Config.load().window_size


def test_rolling_window_is_bounded():
    w = RollingWindow(3)
    from drone_analyst.perception import parse_description
    for i in range(10):
        f = make_frame(i, f"10:00:{i:02d}", "Garage", "Blue Ford F150 truck parked at garage")
        w.push(f, parse_description(f.description, "Garage"))
    assert len(w.recent()) == 3 and w.recent()[-1].startswith("[10:00:09]")


def test_one_line_summary_mentions_the_key_facts(demo):
    s = summary.one_line_summary(demo[0].index)
    assert s.count("\n") == 0
    assert "37 frames" in s and "3 vehicles" in s and "Possible intrusion" in s and "Blue Ford F150 (2 visits)" in s


def test_llm_context_text_is_size_bounded(demo):
    idx = demo[0].index
    full = summary.build_context_text(idx, max_chars=6000)
    tiny = summary.build_context_text(idx, max_chars=700)
    assert len(full) <= 6000 and len(tiny) <= 700
    assert "ENTITIES" in full and "ALERTS" in full
