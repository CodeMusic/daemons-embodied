"""The gate (embodied/basal_ganglia/gate.py): four questions, the classes, ROAM, ASK FIRST and the log."""

from __future__ import annotations

import json
import threading
from datetime import datetime, time as daytime

import pytest

from conftest import write_body
from embodied import sheet as sheets
from embodied.basal_ganglia.gate import (
    ALLOWED,
    ASK,
    DROPPED,
    GO,
    GONE,
    NO_GO,
    REFUSED,
    AskFirst,
    Gate,
    GateLog,
    quiet,
    room_from,
)
from embodied.basal_ganglia.repertoire import Repertoire
from embodied.clock import Clock, StepClock

NOON = datetime(2026, 11, 30, 12, 0)
MIDNIGHT = datetime(2026, 11, 30, 23, 30)


def _act(name, klass, origin="given", **more):
    record = {
        "name": name,
        "says": f"do {name.lower()}",
        "origin": origin,
        "uses": ["arm"],
        "from": "any",
        "flows": True,
        "class": klass,
        "takes": [],
        "does": {"native": "wave"},
        "knows": {"ms": 500},
    }
    record.update(more)
    return record


@pytest.fixture
def made(tmp_path, good, good_actions):
    """A gate over the test body, with a walk, a bark, a send and a tried action besides its own two."""

    def make(wall=NOON, answer=None, **kw):
        good_actions["WALK"] = _act("WALK", "travel")
        good_actions["BARK"] = _act("BARK", "sound", uses=["voice"])
        good_actions["SEND"] = _act("SEND", "sends", uses=["voice"])
        good_actions["SPIN"] = _act("SPIN", "gesture", origin="tried")
        good_actions["LOOK"] = _act("LOOK", "asks", uses=["voice"], does={"reads": "eye"})
        sheet = sheets.read(write_body(tmp_path / "b", good, good_actions))
        rep = Repertoire(sheet, natives={"wave"})
        clock = StepClock()
        told: list[str] = []
        asker = AskFirst([told.append], clock=clock)
        if answer is not None:
            # A person who answers as soon as the question is put.
            asker = AskFirst([told.append, lambda q: asker.answer(answer, "voice")], clock=clock)
        gate = Gate(sheet, rep, asker, GateLog(), wall=lambda: wall, **kw)
        gate.told = told
        return gate

    return make


# --------------------------------------------------------------------------------------- 1, KNOWN?


def test_an_unknown_name_is_dropped_and_logged(made):
    gate = made()
    p = gate.passes("FLY", written="{fly}", by="person")
    assert not p.runs and p.outcome == DROPPED and p.verdict.why == "it is not in the repertoire"
    assert gate.log.recent[-1]["outcome"] == "dropped" and gate.log.recent[-1]["written"] == "{fly}"


def test_arguments_that_do_not_fit_are_dropped(made):
    gate = made()
    assert gate.judge("WAVE", {"times": 9}).outcome == DROPPED
    assert gate.judge("WAVE", {"colour": 3}).outcome == DROPPED
    v = gate.judge("wave", {"times": 3})
    assert v.outcome == GO and v.args == {"times": 3, "way": "wide"}


# ------------------------------------------------------------------------------------- 2, FROM HERE?


def test_the_way_to_where_an_action_starts_is_found_and_passed_on(made, good_actions):
    good_actions["WAVE"]["from"] = "up"
    gate = made()
    v = gate.judge("WAVE", posture="down")
    assert v.outcome == GO and [a.name for a in v.way] == ["RAISE"]
    assert gate.judge("WAVE", posture="up").way == ()


def test_no_way_there_is_dropped(made, good_actions):
    good_actions["RAISE"]["from"] = "down"
    gate = made()
    assert gate.judge("RAISE", posture="up").outcome == DROPPED


# -------------------------------------------------------------------------------------- 3, ALLOWED?


def test_a_gesture_goes_and_a_thing_that_asks_goes(made):
    gate = made()
    assert gate.judge("RAISE").outcome == GO
    assert gate.judge("LOOK").outcome == GO


def test_a_sound_goes_by_day_and_not_in_the_quiet_hours(made):
    assert made(wall=NOON).judge("BARK").outcome == GO
    v = made(wall=MIDNIGHT).judge("BARK")
    assert v.outcome == NO_GO and v.why == "it is the quiet hours"
    assert made(wall=MIDNIGHT, quiet_hours=None).judge("BARK").outcome == GO


def test_quiet_hours_may_cross_midnight_or_not():
    night = (daytime(22), daytime(7))
    assert quiet(daytime(23), night) and quiet(daytime(6, 59), night) and not quiet(daytime(7), night)
    nap = (daytime(13), daytime(15))
    assert quiet(daytime(14), nap) and not quiet(daytime(16), nap)


def test_roam_is_off_at_start_and_travel_is_no_go_until_a_person_turns_it_on(made):
    gate = made()
    assert not gate.roam
    assert gate.judge("WALK", room=True).outcome == NO_GO
    gate.set_roam(True)
    assert gate.judge("WALK", room=True).outcome == GO
    v = gate.judge("WALK", room=None)
    assert v.outcome == ASK and v.question == "I cannot see the way ahead. May I walk?"
    assert gate.judge("WALK", room=False).outcome == ASK


def test_lifted_turns_roam_off(made):
    gate = made()
    gate.set_roam(True)
    gate.lifted()
    assert not gate.roam and gate.judge("WALK", room=True).outcome == NO_GO


def test_a_low_cell_refuses_travel_and_heat_keeps_it_in_place(made):
    gate = made()
    gate.set_roam(True)
    gate.low_cell = True
    assert gate.judge("WALK", room=True).why == "its cell is low"
    gate.low_cell, gate.resting = False, True
    assert gate.judge("WALK", room=True).outcome == NO_GO
    assert gate.judge("RAISE").outcome == GO  # a gesture in place
    assert gate.judge("BARK").outcome == GO


def test_an_untrusted_action_asks_first(made):
    gate = made()
    v = gate.judge("SPIN")
    assert v.outcome == ASK and v.question == "May I try something new? I would do spin."
    gate.repertoire.trust("SPIN")
    assert gate.judge("SPIN").outcome == GO


def test_hands_four_always_ask_even_when_trusted(made):
    gate = made()
    gate.repertoire.trust("SEND")
    v = gate.judge("SEND")
    assert v.outcome == ASK and v.question.startswith("May I send something?")


def test_no_go_is_stricter_than_ask(made):
    gate = made()
    gate.repertoire.trust("WALK", False)  # untrusted travel with ROAM off: still no-go, not a question
    assert gate.judge("WALK", room=True).outcome == NO_GO


# --------------------------------------------------------------------------------- 4, WITHIN LIMITS?


def test_a_pose_outside_a_joints_range_is_dropped(made, good_actions):
    good_actions["RAISE"]["does"] = {"keyframes": [{"ms": 400, "pose": {"shoulder": 60, "elbow": 90}}]}
    gate = made()
    action = gate.repertoire.action("RAISE")
    # The sheet already refuses such a pose when it is read, so make one past the reader as a learned action would.
    import dataclasses

    from embodied.sheet import Keyframe

    bad = dataclasses.replace(
        action, does=dataclasses.replace(action.does, keyframes=(Keyframe(400, {"shoulder": 95.0, "elbow": 90.0}),))
    )
    gate.repertoire._by["RAISE"] = bad
    v = gate.judge("RAISE")
    assert v.outcome == DROPPED and "outside its limits" in v.why


# ------------------------------------------------------------------------------------- ASK FIRST


def test_ask_first_is_said_and_a_yes_lets_it_run(made):
    gate = made(answer=True)
    p = gate.passes("SPIN", by="person")
    assert p.runs and p.outcome == ALLOWED and gate.asker.by == "voice"
    assert gate.told == ["May I try something new? I would do spin."]
    assert gate.log.recent[-1]["outcome"] == "asked and allowed"


def test_a_no_is_refused(made):
    gate = made(answer=False)
    p = gate.passes("SPIN", by="person")
    assert not p.runs and p.outcome == REFUSED


def test_ten_seconds_of_silence_is_a_no():
    clock = StepClock()
    asker = AskFirst(clock=clock)
    assert asker.ask("May I?") is False and clock.now() >= 10 and asker.by is None


def test_an_answer_from_another_thread_is_heard():
    put = threading.Event()
    asker = AskFirst([lambda q: put.set()], clock=Clock(), wait_s=5)  # the real clock: the other thread needs time
    threading.Thread(target=lambda: (put.wait(), asker.answer(True, "pat"))).start()
    assert asker.ask("May I?") is True and asker.by == "pat"


def test_an_answer_with_no_question_open_is_ignored_and_stop_answers_no():
    asker = AskFirst(clock=StepClock())
    assert asker.answer(True, "phone") is False
    asker2 = AskFirst([lambda q: asker2.cancel()], clock=StepClock())
    assert asker2.ask("May I?") is False and asker2.by == "stop"


def test_a_failing_phone_does_not_stop_the_voice_asking():
    told = []

    def broken(q):
        raise OSError("no phone")

    asker = AskFirst([broken, told.append], clock=StepClock())
    asker.ask("May I?")
    assert told == ["May I?"]


# ------------------------------------------------------------------------------------------- the log


def test_every_beat_is_logged_with_its_outcome_in_a_file(made, tmp_path):
    gate = made()
    gate.log = GateLog(tmp_path / "state" / "gate.jsonl")
    gate.passes("RAISE", by="person")
    gate.passes("FLY", by="person")
    gate.passes("WALK", room=True, by="person")
    lines = [json.loads(l) for l in (tmp_path / "state" / "gate.jsonl").read_text().splitlines()]
    assert [(l["name"], l["outcome"]) for l in lines] == [("RAISE", GONE), ("FLY", "dropped"), ("WALK", "dropped")]
    assert lines[2]["why"] == "ROAM is off"


def test_room_from_a_range_reading():
    assert room_from({"m": 1.2}) is True
    assert room_from({"m": 0.1}) is False
    assert room_from({"m": None}) is True  # nothing in range
    assert room_from(None) is None and room_from({}) is None and room_from({"m": "far"}) is None


def test_the_open_question_can_be_read_while_it_is_open():
    seen = []
    asker = AskFirst([lambda q: seen.append(asker.question), lambda q: asker.answer(True, "pat")], clock=StepClock())
    assert asker.question is None
    assert asker.ask("May I?") is True
    assert seen == ["May I?"] and asker.question is None
