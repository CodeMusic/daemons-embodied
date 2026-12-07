"""The motion engine (embodied/cerebellum/): range, speed and rest held, joints started a few at a time, manner,
channels, the idle layer."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

import bodies
from conftest import write_body
from embodied import sheet as sheets
from embodied.basal_ganglia.repertoire import Repertoire
from embodied.cerebellum import motion
from embodied.cerebellum.idle import Idle, Layer
from embodied.cerebellum.manner import EVEN, Feeling, mood
from embodied.cerebellum.motion import Channels, Engine, plan
from embodied.clock import StepClock


class Body:
    def __init__(self, clock=None):
        self.sent: list = []
        self.clock = clock

    def move(self, targets, ms):
        self.sent.append(("move", round(self.clock.now(), 3) if self.clock else None, dict(targets), ms))

    def run(self, native, args=None):
        self.sent.append(("run", native, dict(args or {})))


@pytest.fixture
def sheet(tmp_path, good, good_actions):
    good["joints"].append({"id": "wrist", "channel": "hand", "min": -30, "max": 30, "rest": 0, "top_speed": 60})
    good_actions["FLICK"] = {
        "name": "FLICK", "says": "flick the wrist", "origin": "given", "uses": ["hand"], "from": "any",
        "flows": True, "class": "gesture", "takes": [],
        "does": {"keyframes": [{"ms": 400, "pose": {"wrist": 20}}, {"ms": 800, "pose": {"wrist": -20}}]},
        "knows": {"ms": 1200},
    }
    return sheets.read(write_body(tmp_path / "b", good, good_actions))


def test_a_move_is_never_quicker_than_the_joint_allows(sheet):
    p = plan(sheet, sheet.action("FLICK"), {"wrist": 0}, feeling=Feeling(1, 1))  # tempo 1.5, size 0.9
    # Its tempo asks for 267 ms and 534 ms; 18 degrees at 60 a second takes 300, and then 36 degrees 600.
    assert [s.targets["wrist"] for s in p.steps] == [18.0, -18.0]
    assert [s.ms for s in p.steps] == [300, 600] and p.ms == 900


def test_a_pose_is_brought_inside_the_range(sheet):
    p = plan(sheet, sheet.action("FLICK"), {"wrist": 0}, feeling=Feeling(valence=1, arousal=-1))  # size 1.3
    assert p.steps[0].targets == {"wrist": 26.0}
    big = plan(sheet, sheet.action("FLICK"), {"wrist": 25}, feeling=Feeling(valence=1, arousal=-1))
    assert all(-30 <= a <= 30 for s in big.steps for a in s.targets.values())


def test_manner_scales_an_in_place_action_but_not_a_change_of_posture(sheet):
    flick = sheet.action("FLICK")
    calm = plan(sheet, flick, {"wrist": 0}, feeling=Feeling(0.4, -0.6))
    quick = plan(sheet, flick, {"wrist": 0}, feeling=Feeling(0.6, 0.9))
    assert calm.steps[0].targets["wrist"] > quick.steps[0].targets["wrist"]  # slow and wide, quick and small
    raise_ = sheet.action("RAISE")
    p = plan(sheet, raise_, {"shoulder": 0, "elbow": 10}, feeling=Feeling(1, 1))
    assert p.pose["shoulder"] == 60 and p.pose["elbow"] == 90 and p.ms < 400 + 1  # quicker, never wider


def test_only_so_many_joints_start_together(sheet, monkeypatch):
    monkeypatch.setattr(motion, "MOVERS", 1)
    p = plan(sheet, sheet.action("RAISE"), {"shoulder": 0, "elbow": 10})
    assert [(s.at_ms, sorted(s.targets)) for s in p.steps] == [(0, ["elbow"]), (40, ["shoulder"])]
    assert p.steps[1].ms == p.steps[0].ms - 40


def test_a_native_routine_keeps_its_arguments_and_is_not_timed_by_manner(sheet):
    p = plan(sheet, sheet.action("WAVE"), {}, {"times": 3}, Feeling(0, 1))
    assert p.native == "wave" and p.args == {"times": 3} and p.ms == sheet.action("WAVE").knows.ms  # a guess only


class Routine(Body):
    """A body that plays a routine at its own speed and says, through status(), when it is still at it."""

    def __init__(self, clock, seconds):
        super().__init__(clock)
        self.seconds, self.until = seconds, None

    def run(self, native, args=None):
        super().run(native, args)
        self.until = self.clock.now() + self.seconds * float((args or {}).get("times", 1))

    def status(self):
        busy = self.until is not None and self.clock.now() < self.until
        return type("S", (), {"moving": frozenset({"arm"}) if busy else frozenset()})()


def test_a_routine_is_over_when_the_body_says_so_whatever_the_manner_or_its_arguments(sheet):
    wave = sheet.action("WAVE")
    for times in (1, 4):
        clock = StepClock()
        engine = Engine(sheet, Routine(clock, 0.5), clock)
        r = engine.play(wave, {"times": times}, Feeling(1, 1))  # a quick manner does not end it sooner
        assert r.finished and clock.now() == pytest.approx(0.5 * times, abs=0.05)


def test_a_routine_that_never_ends_is_cut_short(sheet, monkeypatch):
    monkeypatch.setattr(motion, "ROUTINE_LONGEST_S", 1.0)
    clock = StepClock()
    engine = Engine(sheet, Routine(clock, 1000), clock)
    assert not engine.play(sheet.action("WAVE")).finished


def test_the_engine_plays_moves_at_their_times_and_knows_the_posture_after(sheet):
    clock = StepClock()
    body = Body(clock)
    engine = Engine(sheet, body, clock)
    assert engine.posture == "down" and engine.pose["shoulder"] == 0
    r = engine.play(sheet.action("RAISE"))
    assert r.finished and r.holds and engine.posture == "up" and engine.pose["shoulder"] == 60
    assert body.sent[0][0] == "move" and clock.now() == pytest.approx(0.4, abs=0.05)


def test_an_action_waits_for_its_channel(sheet):
    clock = StepClock()
    engine = Engine(sheet, Body(clock), clock)
    engine.channels.take(("arm",), 0.0, 1000)
    engine.play(sheet.action("RAISE"))
    assert clock.now() >= 1.4


def test_a_long_hold_earns_its_channel_a_rest():
    class Lim:
        hold_s, rest_ratio = 5, 2.0

    class S:
        limits = Lim()

    ch = Channels(S())
    ch.take(("legs",), 0.0, 3000)
    assert ch.free_at(("legs",)) == 3.0
    ch.take(("legs",), 10.0, 7000)  # two seconds over the hold: four seconds' rest
    assert ch.free_at(("legs",)) == pytest.approx(21.0)
    ch.clear()
    assert ch.free_at(("legs",)) == 0.0


def test_stop_ends_a_play_between_one_move_and_the_next(sheet):
    clock = StepClock()
    body = Body(clock)
    engine = Engine(sheet, body, clock)
    original = clock.sleep

    def sleep(s):
        original(s)
        if clock.now() > 0.2:
            engine.stop()

    clock.sleep = sleep
    r = engine.play(sheet.action("FLICK"))
    assert not r.finished and len(body.sent) == 1 and engine.posture == "down"


def test_moods_by_name_and_their_lights():
    assert mood("curious") == Feeling(0.3, 0.5) and mood("Calm") == Feeling(0.4, -0.6) and mood("bored") is None
    glad, low = Feeling(1, 0).lights, Feeling(-1, 0).lights
    assert glad.colour[0] > glad.colour[2] and low.colour[2] > low.colour[0]
    assert Feeling(0, 0.9).lights.rhythm == "pulse" and Feeling(0, -0.9).lights.rhythm == "breathe"
    assert Feeling(5, -5) == Feeling(1, -1)
    with pytest.raises(ValueError):
        Feeling("glad", 0)


def test_every_body_here_plays_every_action_it_has_on_its_own_sheet():
    for w in bodies.without_hardware() + bodies.with_standin():
        rep = Repertoire(w.sheet, w.driver_class.natives)
        clock = StepClock()
        engine = Engine(w.sheet, Body(clock), clock)
        for action in rep.actions:
            p = plan(w.sheet, action, engine.pose)
            for s in p.steps:
                w.sheet.check_move(s.targets, s.ms)  # every move it would send, the sheet allows


# ---------------------------------------------------------------------------------------- the idle layer


@pytest.fixture
def headed(tmp_path, good):
    good["joints"] += [
        {"id": "turn", "channel": "head", "min": -90, "max": 90, "rest": 0, "top_speed": 300},
        {"id": "tip", "channel": "head", "min": -45, "max": 45, "rest": 0, "top_speed": 300},
        {"id": "nod", "channel": "head", "min": -45, "max": 30, "rest": 0, "top_speed": 300},
    ]
    good["frame"]["links"] += [
        {"id": "neck", "parent": "body", "at_m": [0.06, 0.0, 0.0], "length_m": 0.04},
        {"id": "turn", "parent": "neck", "length_m": 0.0, "joint": "turn", "axis": "yaw"},
        {"id": "tip", "parent": "turn", "length_m": 0.0, "joint": "tip", "axis": "roll"},
        {"id": "head", "parent": "tip", "length_m": 0.05, "joint": "nod"},
    ]
    return sheets.read(write_body(tmp_path / "h", good))


def test_the_idle_layer_finds_its_joints_from_the_frame(headed, tmp_path):
    idle = Idle(headed)
    assert (idle.glance, idle.sway, idle.breath) == ("turn", "tip", "nod")
    bare = Idle(sheets.read(write_body(tmp_path / "bare")))  # the arm's only chain ends in a foot
    assert (bare.glance, bare.sway, bare.breath) == (None, None, None)
    assert bare.targets(1.0, {}) == {}


def test_it_breathes_sways_as_it_speaks_glances_and_freezes_to_listen(headed):
    idle = Idle(headed)
    t = idle.targets(1.0, {})
    assert set(t) == {"nod"} and 0 < t["nod"] <= 2.0
    idle.speaking, idle.toward = True, -80
    t = idle.targets(0.4, {})
    assert set(t) == {"nod", "tip", "turn"} and t["turn"] == -35
    assert idle.targets(0.4, {}, busy={"head"}) == {}  # it yields to an action on the channel
    idle.listening = True
    assert idle.targets(0.4, {}) == {}


# ------------------------------------------------------------------------------------ the idle layer, running


@pytest.fixture
def living(headed):
    clock = StepClock(1.0)
    body = Body(clock)
    engine = Engine(headed, body, clock)
    p = SimpleNamespace(sheet=headed, body=body, clock=clock, engine=engine, idle=Idle(headed), still=False,
                        feeling=EVEN, gate=SimpleNamespace(resting=False, low_cell=False))
    return p, Layer(p)


def ticks(p, layer, n):
    out = []
    for _ in range(n):
        out.append(layer.tick())
        p.clock.sleep(0.1)
    return [s for s in out if s]


def test_the_idle_layer_moves_the_body_and_leaves_its_pose_alone(living):
    p, layer = living
    before = dict(p.engine.pose)
    sent = ticks(p, layer, 40)
    assert sent and all(set(s) == {"nod"} and abs(s["nod"] - before["nod"]) <= 2.7 for s in sent)
    assert p.engine.pose == before  # a breath is never where the next breath is measured from


def test_the_idle_layer_is_still_after_stop_while_resting_and_while_it_listens(living):
    p, layer = living
    for where, what in ((p, "still"), (p.gate, "resting"), (p.gate, "low_cell"), (p.idle, "listening")):
        setattr(where, what, True)
        assert ticks(p, layer, 10) == []
        setattr(where, what, False)
    assert ticks(p, layer, 10)


def test_the_idle_layer_yields_to_an_action_on_its_channel(living):
    p, layer = living
    p.engine._playing.append(("head",))
    assert ticks(p, layer, 10) == []


def test_it_looks_toward_a_sound_no_quicker_than_it_should_and_looks_back(living):
    p, layer = living
    rest = p.engine.pose["turn"]
    layer.notice(SimpleNamespace(name="HEARD", detail={"deg": 340}))  # a bearing all the way round is to one side
    start = p.clock.now()
    assert layer.tick()["turn"] == -20
    assert layer.tick() == {}  # still on its way
    assert layer._again - start >= 20 / 60 - 0.01
    assert p.engine.idled["turn"] == -20
    ticks(p, layer, 40)
    assert p.idle.toward is None and "turn" not in p.engine.idled and p.engine.pose["turn"] == rest
