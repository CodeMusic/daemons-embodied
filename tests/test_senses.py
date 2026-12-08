"""Readings into events (embodied/senses/events.py), the reflexes they bring (embodied/brainstem/reflexes.py), and
the loop that reads the senses and hands them on (embodied/senses/feel.py). No kind of body is named here."""

from __future__ import annotations

from types import SimpleNamespace

from conftest import write_body
from embodied import sheet as sheets
from embodied.brainstem.reflexes import WARM, Reflexes
from embodied.brainstem.stop import HOLD_S
from embodied.clock import StepClock
from embodied.senses import events as ev
from embodied.senses.events import Event, Events
from embodied.senses.feel import Senses

LEVEL = {"roll_deg": 0.0, "pitch_deg": 0.0, "turn_dps": 0.0}


def made(tmp_path, good, good_actions, **sheet_changes):
    good.update(sheet_changes)
    return sheets.read(write_body(tmp_path / "b", good, good_actions))


def felt(events, clock, name, readings, step=0.05):
    """Feed readings a step apart; return the names of the events, in order."""
    out = []
    for r in readings:
        out += [e.name for e in events.feel(name, r)]
        clock.sleep(step)
    return out


def g(x):
    return {**LEVEL, "up_g": x}


# ------------------------------------------------------------------------------------------------- events


def test_a_lift_then_lightness_is_picked_up_and_a_push_then_stillness_put_down(tmp_path, good, good_actions):
    clock = StepClock()
    e = Events(made(tmp_path, good, good_actions), clock)
    assert felt(e, clock, "balance", [g(1.0), g(1.0), g(1.25), g(1.05), g(0.7)]) == ["PICKED_UP"]
    assert e.carried
    assert felt(e, clock, "balance", [g(0.95), g(1.3)] + [g(1.0)] * int(ev.STILL_S / 0.05 + 2)) == ["PUT_DOWN"]
    assert not e.carried


def test_a_bump_is_not_a_lift(tmp_path, good, good_actions):
    clock = StepClock()
    e = Events(made(tmp_path, good, good_actions), clock)
    assert felt(e, clock, "balance", [g(1.3)] + [g(1.0)] * 30 + [g(0.7)]) == []  # lightness too long after
    assert felt(e, clock, "balance", [LEVEL, LEVEL]) == []  # a body whose balance cannot tell never is lifted


def test_a_held_body_that_is_jostled_is_not_put_down_until_it_is_still(tmp_path, good, good_actions):
    clock = StepClock()
    e = Events(made(tmp_path, good, good_actions), clock)
    felt(e, clock, "balance", [g(1.3), g(0.7)])
    assert felt(e, clock, "balance", [g(1.3), g(1.2), g(0.9), g(1.0), g(1.15), g(1.0)]) == []
    assert felt(e, clock, "balance", [g(1.0)] * 12) == ["PUT_DOWN"]


def test_a_pat_and_a_stroke_are_patted_and_a_hold_is_not(tmp_path, good, good_actions):
    clock = StepClock()
    e = Events(made(tmp_path, good, good_actions), clock)
    untouched = {"pad": None, "stroke": None}
    assert felt(e, clock, "touch", [{"pad": "front", "stroke": None}] * 3 + [untouched]) == ["PATTED"]
    assert felt(e, clock, "touch", [{"pad": "rear", "stroke": "forward"}, {"pad": "rear", "stroke": "forward"}, untouched]) == ["PATTED"]
    held = [{"pad": "front", "stroke": None}] * int(HOLD_S / 0.05 + 2) + [untouched]
    assert felt(e, clock, "touch", held) == []  # held that long it was STOP, which is Held's, not a pat


def test_something_coming_near_and_a_sound_after_quiet(tmp_path, good, good_actions):
    clock = StepClock()
    e = Events(made(tmp_path, good, good_actions), clock)
    near = felt(e, clock, "range", [{"m": 1.0}, {"m": 0.2}, {"m": 0.25}, {"m": 0.35}, {"m": 0.2}, {"m": 0.5}, {"m": 0.1}])
    assert near == ["NEAR", "NEAR"]  # once in, it must go well out before it comes near again
    heard = felt(e, clock, "ears", [{"deg": None}, {"deg": 40}, {"deg": 60}, {"deg": None}, {"deg": 300}])
    assert heard == ["HEARD", "HEARD"]
    assert e.feel("no_such_sense", {"m": 0.1}) == [] and e.feel("range", None) == []


# ----------------------------------------------------------------------------------------------- reflexes


class Program:
    """All the reflexes and the loop need of a body program, written down as it is called."""

    def __init__(self, sheet, readings=None):
        self.sheet = sheet
        self.clock = StepClock()
        self.calls = []
        self.readings = readings or {}
        self.asking = False  # whether ASK FIRST has a question open, for a pat to answer
        self.gate = SimpleNamespace(lifted=lambda: self.calls.append("lifted"),
                                    asker=SimpleNamespace(answer=lambda yes, by: self.asking and yes and by == "pat"))
        self.reflex = SimpleNamespace(stop=lambda: self.calls.append("stop"), pull=lambda s, settle=True: self.calls.append(f"STOP {s}"))
        self.fall = SimpleNamespace(feel=lambda r: r.get("roll_deg", 0) > 40)
        self.watch = SimpleNamespace(feel=lambda status: self.calls.append("watch"))
        self.body = SimpleNamespace(sense=lambda name: self.readings[name], status=lambda: "a status")

    def do(self, name, args, written="", by="model"):
        assert by == "reflex"  # a reflex waits for no mind
        self.calls.append(f"do {name}")
        return name

    def mood(self, word):
        self.calls.append(f"mood {word}")


def test_each_reflex_plays_the_actions_its_sheet_names(tmp_path, good, good_actions):
    sheet = made(tmp_path, good, good_actions, reflexes={"picked_up": ["WAVE"], "put_down": ["RAISE"], "patted": ["WAVE", "RAISE"]})
    p = Program(sheet)
    r = Reflexes(p)
    assert r.on(Event("PICKED_UP", 0)) == ("WAVE",)
    assert p.calls == ["lifted", "stop", "do WAVE"]  # ROAM off and halted before it plays
    p.calls.clear()
    r.on(Event("PATTED", 0))
    assert p.calls == [f"mood {WARM}", "do WAVE", "do RAISE"]
    p.calls.clear()
    p.asking = True
    assert r.on(Event("PATTED", 0)) == () and p.calls == [f"mood {WARM}"]  # a yes, and not a reflex as well
    p.calls.clear()
    assert r.on(Event("NEAR", 0)) == () and r.risen() == () and p.calls == []  # no reflex named for these


def test_the_loop_feeds_the_fall_the_hold_the_watch_and_the_reflexes(tmp_path, good, good_actions):
    sheet = made(tmp_path, good, good_actions, reflexes={"patted": ["WAVE"], "fell": ["RAISE"]})
    readings = {"balance": dict(LEVEL), "touch": {"pad": None, "stroke": None}, "range": {"m": None}, "ears": {"deg": None},
                "eye": {}, "cell": {}}
    p = Program(sheet, readings)
    heard = []
    s = Senses(p, heard=heard.append)
    s.poll()
    assert p.calls == ["watch"]  # the status, once a second
    readings["touch"] = {"pad": "front", "stroke": "back"}
    assert [e.name for e in s.poll()] == ["PATTED"] and "do WAVE" in p.calls
    readings["balance"] = {**LEVEL, "roll_deg": 60}  # fallen
    s.poll()
    readings["balance"] = dict(LEVEL)  # level again: the fall reflex settled it, and now it rises
    p.calls.clear()
    s.poll()
    assert p.calls == ["do RAISE"]
    p.clock.sleep(0.3)
    readings["range"] = {"m": 0.1}
    assert [e.name for e in s.poll()] == ["NEAR"] and [e.name for e in heard] == ["NEAR"]


def test_a_hand_held_on_it_is_stop(tmp_path, good, good_actions):
    readings = {"balance": dict(LEVEL), "touch": {"pad": "front", "stroke": None}, "range": {"m": None}, "ears": {"deg": None}, "eye": {}, "cell": {}}
    p = Program(made(tmp_path, good, good_actions), readings)
    s = Senses(p)
    for _ in range(int(HOLD_S / 0.05) + 2):
        s.poll()
        p.clock.sleep(0.05)
    assert "STOP touch" in p.calls
