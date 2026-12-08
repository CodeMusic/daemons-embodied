"""Performing an answer (turn/performance/perform.py) and the body program it is a client of (embodied/program.py)."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

import pytest

import bodies
from embodied.basal_ganglia.gate import AskFirst
from embodied.basal_ganglia.repertoire import Repertoire
from embodied.clock import StepClock
from embodied.driver import Checked
from embodied.program import BodyProgram
from turn.performance.perform import Performer, backchannel
from turn.words.sayable import sayable


@dataclass
class Rec:
    name: str
    also: tuple = ()
    takes: tuple = ()


@dataclass
class Done:
    name: str
    ran: bool = True
    reading: Any = None


class FakeHandle:
    def __init__(self, log, name, holds, asks, reading=None, ran=True):
        self.log, self.name, self.holds, self.asks = log, name, holds, asks
        self._d = Done(name, ran, reading)

    def wait(self, timeout=None):
        self.log.append(f"waited {self.name}")
        return self._d


class FakeBody:
    """Writes down every call. WAG flows, SIT holds, LOOK asks, NOPE is refused by its gate."""

    def __init__(self):
        self.log: list[str] = []

    def do(self, name, args=None, written="", by="model", asked=""):
        self.log.append(f"do {name}")
        return FakeHandle(self.log, name, holds=name in ("SIT", "NOPE"), asks=name == "LOOK",
                          reading={"seen": "a red ball"} if name == "LOOK" else None, ran=name != "NOPE")

    def mood(self, word):
        self.log.append(f"mood {word}")

    def interrupt(self):
        self.log.append("interrupt")

    def listening(self, on):
        self.log.append(f"listening {on}")

    def speaking(self, on):
        pass


class FakeVoice:
    def __init__(self, log, on_say=None):
        self.log, self.on_say, self.level, self.was_cut = log, on_say, 1.0, False

    def say(self, text):
        self.log.append(f"say {text}")
        if self.on_say:
            self.on_say(text)
        return "" if self.was_cut else text

    def duck(self, level):
        self.level = level

    def cut(self):
        self.was_cut = True
        self.log.append("cut")


ACTIONS = [Rec("WAG"), Rec("SIT"), Rec("LOOK"), Rec("NOPE")]


def performer(on_say=None):
    body = FakeBody()
    voice = FakeVoice(body.log, on_say)
    return Performer(voice, body, ACTIONS, moods=["CURIOUS"]), body, voice


def test_beats_are_performed_in_order_as_they_arrive():
    p, body, _ = performer()
    out = p.perform(["Hello there. {wa", "g} Sit with me? {SIT} Good."])
    assert body.log == [
        "say Hello there.",
        "do WAG",  # flows: the words after it go on at once
        "say Sit with me?",
        "do SIT", "waited SIT",  # holds: the next words wait
        "say Good.",
        "waited WAG",  # what flowed is remembered once it has run
    ]
    assert out.said == ["Hello there.", "Sit with me?", "Good."] and out.done == ["SIT", "WAG"]


def test_the_first_beat_is_performed_before_the_answer_has_ended():
    p, body, _ = performer()
    seen = []

    def answer():
        yield "Hi. "
        seen.append(list(body.log))
        yield "{SIT}"

    p.perform(answer())
    assert seen == [["say Hi."]]


def test_an_action_that_asks_ends_this_part_and_hands_its_reading_back():
    p, body, _ = performer()
    out = p.perform(["Let me see... {LOOK} that is a ", "very red ball."])
    assert out.asked == ("LOOK", {"seen": "a red ball"})
    assert out.said == ["Let me see..."] and "say that is a very red ball." not in body.log


def test_a_refused_action_is_not_remembered_and_the_words_still_are():
    p, _, _ = performer()
    out = p.perform(["May I? {NOPE} Never mind."])
    assert out.done == [] and out.said == ["May I?", "Never mind."]


def test_an_unknown_action_is_dropped_and_never_spoken():
    p, body, _ = performer()
    out = p.perform(["I can {FLY} too."])
    assert out.dropped == ["{FLY}"] and body.log == ["say I can too."]


def test_tool_calls_are_performed_where_they_were_made():
    p, body, _ = performer()
    p.perform(["Watch this. ", ("SIT", {}), "Done."])
    assert body.log[:3] == ["say Watch this.", "do SIT", "waited SIT"]


def test_a_mood_in_braces_is_a_manner_beat():
    p, body, _ = performer()
    p.perform(["{curious} What is that?"])
    assert body.log == ["mood curious", "say What is that?"]


def test_every_line_is_made_sayable():
    assert sayable("The Daemons met a DAEMON and a daemon.") == "The Daymons met a DAYMON and a daymon."
    p, body, _ = performer()
    p.perform(["I am your daemon."])
    assert body.log == ["say I am your daymon."]


def test_spoken_over_in_two_stages():
    holder = {}

    def on_say(text):
        if text == "One.":
            holder["p"].heard_maybe()
            assert holder["v"].level == 0.25
            assert holder["p"].heard_speech("wait, wait") is True

    p, body, voice = performer(on_say)
    holder["p"], holder["v"] = p, voice
    out = p.perform(["One. {SIT} Two."])
    assert out.cut and "do SIT" not in body.log and "say Two." not in body.log
    assert "interrupt" in body.log and body.log[-1] == "listening True"
    assert out.said == []  # the sentence was cut: only what reached the speaker is remembered


def test_mm_is_not_an_interruption():
    assert backchannel("Mm.") and backchannel("yeah") and not backchannel("wait a moment")
    holder = {}

    def on_say(text):
        holder["p"].heard_maybe()
        assert holder["p"].heard_speech("mhm") is False

    p, body, voice = performer(on_say)
    holder["p"] = p
    out = p.perform(["One. Two."])
    assert not out.cut and out.said == ["One.", "Two."] and voice.level == 1.0


# ------------------------------------------------------------------------- with the body program, on a body


@pytest.fixture
def program():
    w = bodies.without_hardware()[0]
    clock = StepClock()
    driver = w.driver(clock=clock)
    driver.connect()
    body = Checked(w.sheet, driver)
    rep = Repertoire(w.sheet, w.driver_class.natives)
    prog = BodyProgram(w.sheet, body, rep, asker=AskFirst(clock=clock), clock=clock)
    yield prog
    driver.close()


def _held_and_flowing(rep):
    held = next(a for a in rep.actions if not a.flows and a.ends not in (None, rep.sheet.settle) and a.klass == "gesture")
    flowing = next(a for a in rep.actions if a.flows and a.ends is None and a.klass == "gesture")
    return held, flowing


def test_a_body_program_performs_an_answer_through_its_gate(program):
    held, flowing = _held_and_flowing(program.repertoire)
    voice = FakeVoice([])
    p = Performer(voice, program, program.repertoire.actions, by="person")
    out = p.perform([f"Watch. {{{held.name}}} And {{{flowing.name}}} this. {{FLY}} There."])
    assert out.done == [held.name, flowing.name]
    assert program.engine.posture == held.ends
    outcomes = [(l["name"], l["outcome"]) for l in program.gate.log.recent]
    assert outcomes == [(held.name, "gone"), (flowing.name, "gone")]  # an unknown name never reaches the gate
    assert out.dropped == ["{FLY}"]


def test_travel_is_refused_at_the_gate_while_roam_is_off(program):
    travel = [a for a in program.repertoire.actions if a.klass == "travel"]
    if not travel:
        pytest.skip("this body has no travel")
    d = program.do(travel[0].name, by="person").wait(5)
    assert not d.ran and d.outcome == "dropped"


def test_stop_drops_what_waits_and_settles(program):
    held, flowing = _held_and_flowing(program.repertoire)
    program.engine.channels.take(program.sheet.channels, program.clock.now(), 600_000)  # both must wait
    first = program.do(held.name, by="person")
    second = program.do(flowing.name, by="person")
    program.reflex.pull("phone")
    a, b = first.wait(5), second.wait(5)
    assert a is not None and b is not None and not a.ran and not b.ran
    assert {a.outcome, b.outcome} <= {"stopped"}
    assert program.engine.posture == program.sheet.settle


def test_interrupt_lets_a_must_finish_action_complete(program):
    held, _ = _held_and_flowing(program.repertoire)
    assert held.finish
    h = program.do(held.name, by="person")
    program.interrupt()
    assert h.wait(5).ran


def test_a_mood_reaches_the_engine_and_the_lights(program):
    program.mood("excited")
    assert program.engine.feeling.arousal > 0.5
    program.mood("not a mood")
    assert program.engine.feeling.arousal > 0.5
