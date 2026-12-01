"""STOP (embodied/brainstem/stop.py): five sources, round the gate; every channel halts and the body settles."""

from __future__ import annotations

import pytest

from conftest import write_body
from embodied import sheet as sheets
from embodied.basal_ganglia.gate import AskFirst
from embodied.brainstem.fall import Fall
from embodied.brainstem.stop import SOURCES, Held, Reflex, Watch
from embodied.clock import StepClock
from embodied.driver import Status


class Body:
    """Writes down what it was told, in order."""

    def __init__(self, fail_stop=False):
        self.calls: list[str] = []
        self.fail_stop = fail_stop

    def stop(self):
        self.calls.append("stop")

    def settle(self):
        self.calls.append("settle")


class Gate:
    low_cell = False
    resting = False


def test_every_source_halts_drops_cuts_and_settles_then_says_so_once():
    body, said, done = Body(), [], []
    reflex = Reflex(body, hooks=[lambda: done.append("queue"), lambda: done.append("voice")], tell=said.append)
    for source in ("word", "touch", "phone"):
        body.calls.clear()
        reflex.pull(source)
        assert body.calls == ["stop", "settle"]
    assert done == ["queue", "voice"] * 3 and said == ["Stopped."] * 3
    assert [s for _, s in reflex.pulls] == ["word", "touch", "phone"]
    with pytest.raises(ValueError):
        reflex.pull("model")
    assert set(SOURCES) == {"word", "touch", "phone", "fall", "cell", "heat"}


def test_stop_reaches_the_driver_first_and_a_failing_hook_does_not_keep_it_from_settling():
    body = Body()

    def broken():
        body.calls.append("hook")
        raise RuntimeError("the voice is gone")

    Reflex(body, hooks=[broken]).pull("phone")
    assert body.calls == ["stop", "hook", "settle"]


def test_stop_answers_an_open_question_no():
    clock = StepClock()
    reflex_holder = []
    asker = AskFirst([lambda q: reflex_holder[0].pull("word")], clock=clock)
    reflex_holder.append(Reflex(Body(), asker=asker))
    assert asker.ask("May I try something new?") is False and asker.by == "stop"
    assert clock.now() < 1  # it did not wait out the ten seconds


def test_a_fall_goes_through_the_reflex_and_settles_only_when_level(tmp_path):
    sheet = sheets.read(write_body(tmp_path / "b"))
    body, done = Body(), []
    reflex = Reflex(body, hooks=[lambda: done.append("dropped")])
    fall = Fall(sheet, reflex.as_source("fall"))
    fall.feel({"roll_deg": 60, "pitch_deg": 0, "turn_dps": 0})
    assert body.calls == ["stop"] and done == ["dropped"] and reflex.pulls[-1][1] == "fall"
    fall.feel({"roll_deg": 2, "pitch_deg": 0, "turn_dps": 0})
    assert body.calls == ["stop", "settle"]


def test_a_hand_held_is_stop_and_a_pat_is_not():
    clock, body = StepClock(), Body()
    held = Held(Reflex(body), clock=clock, hold_s=1.5)
    assert not held.feel({"pad": "front", "stroke": None})
    clock.sleep(1.0)
    assert not held.feel({"pad": None, "stroke": None})  # let go: a pat
    held.feel({"pad": "rear", "stroke": None})
    clock.sleep(1.6)
    assert held.feel({"pad": "rear", "stroke": None})
    clock.sleep(1.0)
    assert not held.feel({"pad": "rear", "stroke": None})  # once per hold
    assert body.calls == ["stop", "settle"]
    held.feel({"pad": "rear", "stroke": "forward"})  # a stroke is not a hold
    clock.sleep(5)
    assert not held.feel({"pad": "rear", "stroke": "forward"})


def test_a_low_cell_stops_lies_down_refuses_travel_until_charged(tmp_path):
    sheet = sheets.read(write_body(tmp_path / "b"))  # low_v 6.8, empty_v 6.4
    body, said, gate = Body(), [], Gate()
    watch = Watch(sheet, Reflex(body, tell=said.append), gate)
    watch.feel(Status(cell_v=7.5))
    assert body.calls == [] and not gate.low_cell
    watch.feel(Status(cell_v=6.7))
    assert body.calls == ["stop", "settle"] and gate.low_cell and said == ["My cell is low. I am lying down."]
    watch.feel(Status(cell_v=6.75))
    assert body.calls == ["stop", "settle"]  # said once
    watch.feel(Status(cell_v=7.1))
    assert not gate.low_cell


def test_a_nearly_empty_cell_settles_and_shuts_down(tmp_path):
    sheet = sheets.read(write_body(tmp_path / "b"))
    body, off = Body(), []
    watch = Watch(sheet, Reflex(body), Gate(), shut_down=lambda: off.append(True))
    watch.feel(Status(cell_v=6.3))
    assert body.calls == ["stop", "settle"] and off == [True] and watch.empty
    watch.feel(Status(cell_v=6.2))
    assert off == [True]


def test_heat_rests_the_body_until_it_has_cooled(tmp_path, good):
    good["senses"]["heat"] = {"kind": "heat", "warm_c": 60}
    sheet = sheets.read(write_body(tmp_path / "b", good))
    body, gate = Body(), Gate()
    watch = Watch(sheet, Reflex(body), gate)
    watch.feel(Status(heat_c=61))
    assert gate.resting and body.calls == ["stop", "settle"]
    watch.feel(Status(heat_c=57))
    assert gate.resting
    watch.feel(Status(heat_c=54))
    assert not gate.resting


def test_a_body_with_no_cell_voltages_uses_its_percent(tmp_path, good):
    del good["senses"]["cell"]
    sheet = sheets.read(write_body(tmp_path / "b", good))
    body, gate = Body(), Gate()
    watch = Watch(sheet, Reflex(body), gate)
    watch.feel(Status(cell_percent=50))
    assert not gate.low_cell
    watch.feel(Status(cell_percent=15))
    assert gate.low_cell
