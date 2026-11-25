"""Follow-up question answering (bonus features) over the indexed demo day."""
import pytest

from drone_analyst.agent import parse_time_window


@pytest.mark.parametrize("q,expected", [
    ("what happened between 12:00 and 13:00", ("12:00", "13:00")),
    ("anything at night", ("22:00", "05:00")),
    ("events at 12:00", ("11:45", "12:15")),
    ("activity after 10pm", ("22:00", "23:59")),
    ("before 6am", ("00:00", "06:00")),
    ("show the truck", None),
])
def test_time_window_parsing(q, expected):
    assert parse_time_window(q) == expected


def test_what_objects_were_in_the_video(agent):
    a = agent.ask("What objects were in the video?")
    assert a.intent == "inventory"
    for label in ("Blue Ford F150", "Silver Honda Civic", "White Amazon van", "Fox", "Person (dark hoodie)"):
        assert label in a.text


def test_show_all_truck_events(agent):
    a = agent.ask("Show all truck events")
    assert "7 matching frame(s)" in a.text and "12:00:00" in a.text and "15:55:00" in a.text
    assert len(a.frame_ids) == 7


def test_how_many_times_did_the_truck_enter(agent):
    a = agent.ask("How many times did the blue truck enter?")
    assert "twice" in a.text and "12:00" in a.text and "15:40" in a.text


def test_one_sentence_summary(agent):
    a = agent.ask("Summarize the video in one sentence")
    assert a.intent == "summary" and "\n" not in a.text and "intrusion" in a.text.lower()


def test_alerts_at_night_only(agent):
    a = agent.ask("Any alerts at night?")
    assert "loitering at Main Gate, 00:01" in a.text and "Possible intrusion" in a.text
    assert "battery" not in a.text and "entered 2 times" not in a.text         # daytime alerts excluded


def test_critical_alerts_only_and_security_before_battery(agent):
    a = agent.ask("What should we do about the critical alerts?")
    assert a.intent == "recommend"
    assert "[HIGH]" not in a.text
    first = a.text.split("1. ")[1]
    assert first.startswith("[CRITICAL] Possible intrusion")                     # property threat ranks first
    assert "police" in a.text and "emergency services" in a.text


def test_entity_history_and_pronoun_follow_up(agent):
    first = agent.ask("When was the Honda last seen?")
    assert "Silver Honda Civic" in first.text and "17:30" in first.text
    second = agent.ask("How many times did it come back?")           # "it" -> previous entity
    assert "Silver Honda Civic" in second.text and "twice" in second.text


def test_time_scoped_search(agent):
    a = agent.ask("what was happening between 12:00 and 12:15")
    assert "12:00:00" in a.text and "12:10:00" in a.text and "12:20:00" not in a.text


def test_people_question_uses_kind_filter(agent):
    a = agent.ask("show me all people at night")
    assert "00:00:00" in a.text and "22:28:00" in a.text and "08:30" not in a.text


def test_unanswerable_question_degrades_gracefully(agent):
    assert "No frames matched" in agent.ask("show the helicopter").text


def test_answers_only_cite_logged_facts(agent, demo):
    """Every frame id the agent cites really exists in the index."""
    idx = demo[0].index
    for q in ["show all truck events", "any alerts?", "how many times did the truck enter"]:
        for fid in agent.ask(q).frame_ids:
            assert idx.get_frame(fid) is not None
