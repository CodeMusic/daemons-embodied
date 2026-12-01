"""The PiDog's driver, on the stand-in for its library: each trap the design book lists (Part 12) is covered.

These live in the wrapper's own folder, since only here may a test name the kind of body it is.
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

from embodied import wrapper
from embodied.clock import StepClock
from embodied.driver import Checked, Manner, Sound
from embodied.sheet import Refused

FOLDER = Path(__file__).resolve().parent
W = wrapper.load(FOLDER)
STANDIN = W.module("standin")
DRIVER = W.module("driver")
LIE = dict(W.sheet.posture("lie").pose)


@pytest.fixture
def clock():
    return StepClock()


@pytest.fixture
def dog(clock):
    d = W.driver(standin=True, clock=clock)
    d.connect()
    yield d
    if d._dog is not None:
        d.close()


def soon(test, within_s: float = 1.0) -> bool:
    """Real time: the motion loop and the senses' thread are threads, and run on the real clock."""
    end = time.monotonic() + within_s
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.005)
    return test()


# --------------------------------------------------------------------------------------- it starts as it is


def test_it_starts_where_the_library_starts_the_dog_and_writes_no_jump(dog):
    hw = dog._dog
    assert soon(lambda: hw.legs.last() is not None and hw.head.last() is not None)
    assert hw.legs.last() == [LIE[id] for id in DRIVER.LEGS]
    assert hw.head.last() == [0.0, 0.0, 45.0]  # the library's 45 degrees on the pitch, added by the driver
    assert hw.tail.last() == [0.0]
    assert dog.status().pose == {**LIE, "head_yaw": 0.0, "head_roll": 0.0, "head_pitch": 0.0, "tail": 0.0}


def test_a_channel_is_written_only_when_it_changes(dog):
    hw = dog._dog
    assert soon(lambda: len(hw.legs.written) >= 1)
    time.sleep(0.1)
    before = len(hw.legs.written), len(hw.head.written)
    time.sleep(0.1)  # five beats of the motion loop, and nothing to move
    assert (len(hw.legs.written), len(hw.head.written)) == before


def test_the_head_is_sent_with_the_librarys_offset(dog, clock):
    dog.move({"head_pitch": -10.0, "head_yaw": 20.0}, 300)
    clock.sleep(0.3)
    assert soon(lambda: dog._dog.head.last() == [20.0, 0.0, 35.0])


# --------------------------------------------------------------------------------------------- the traps


def test_the_librarys_trapped_calls_are_never_reached(dog, clock):
    """The stand-in raises on speak, stop_and_lie, close, do_action, the moves and the waits. Playing every kind of
    action, stopping, settling and closing reaches none of them."""
    body = Checked(W.sheet, dog)
    body.run("forward")
    clock.sleep(0.5)
    body.stop()
    body.run("bark")
    body.move({"tail": 30.0}, 100)
    body.light(Manner((0, 128, 255), "breathe", 1.0))
    body.settle()
    clock.sleep(2.0)
    dog.close()
    assert dog._dog is None  # closed, and nothing raised


def test_a_routine_is_read_by_attribute_and_never_through_the_librarys_eval(clock, monkeypatch):
    asked: list[str] = []

    class Table(STANDIN.ActionDict):
        def __getattribute__(self, name):
            if not name.startswith("_"):
                asked.append(name)
            return super().__getattribute__(name)

        def __getitem__(self, name):  # the library's own lookup, which runs eval on the name
            raise AssertionError(f"the driver looked '{name}' up by name")

    monkeypatch.setattr(STANDIN, "ActionDict", Table)
    d = W.driver(standin=True, clock=clock)
    d.connect()
    try:
        d.run("trot", {})
    finally:
        d.close()
    gaits = {k for k, r in DRIVER.ROUTINES.items() if isinstance(r, DRIVER.Gait)}
    assert set(asked) <= gaits | {"stand", "barycenter"} and gaits <= set(asked)


@pytest.mark.parametrize("name", ["__import__", "os.system", "forward; rm", "FORWARD", "", None, 3])
def test_run_takes_only_its_own_keys(dog, name):
    with pytest.raises(Refused):
        dog.run(name, {})


def test_a_routine_takes_no_arguments(dog):
    with pytest.raises(Refused):
        dog.run("forward", {"speed": 100})


def test_backward_is_fitted_into_the_range_and_any_other_routine_that_leaves_it_is_refused(clock, monkeypatch):
    d = W.driver(standin=True, clock=clock)
    d.connect()
    try:
        for pose in d._routines["backward"]:
            assert all(-90 <= a <= 90 for a in pose.values())
        assert max(abs(a) for pose in d._routines["backward"] for a in pose.values()) == 90
    finally:
        d.close()

    real = STANDIN.ActionDict.forward

    def too_far(self):
        frames, part = real.fget(self)
        return [list(f) for f in frames[:-1]] + [[95.0] + list(frames[-1][1:])], part

    monkeypatch.setattr(STANDIN.ActionDict, "forward", property(too_far))
    d = W.driver(standin=True, clock=clock)
    d.connect()
    try:
        with pytest.raises(Refused, match="the library's 'forward' cannot be run.*95 is outside"):
            d.run("forward", {})
        d.run("trot", {})  # the others are untouched
    finally:
        d.close()


def test_stop_waits_for_nothing_not_even_the_call_that_holds_the_body(dog, clock):
    """stop() returns at once while another thread holds the body, and what that thread began is halted as of the
    moment stop() was asked."""
    dog.run("forward", {})
    clock.sleep(0.6)
    held, release = threading.Event(), threading.Event()

    def hold():
        with dog._held():
            held.set()
            release.wait(2)

    t = threading.Thread(target=hold)
    t.start()
    assert held.wait(1)
    began = time.perf_counter()
    dog.stop()
    took_ms = (time.perf_counter() - began) * 1000
    clock.sleep(0.5)  # time goes on while the other call holds the body
    release.set()
    t.join(1)
    assert took_ms < 20
    status = dog.status()
    assert status.moving == frozenset()
    later = dog.status()
    clock.sleep(0.5)
    assert dog.status().pose == later.pose


def test_the_servos_are_sent_the_halted_pose_within_a_beat(dog, clock):
    hw = dog._dog
    dog.run("forward", {})
    clock.sleep(0.7)
    assert soon(lambda: hw.legs.last() is not None and hw.legs.last() != [LIE[id] for id in DRIVER.LEGS])
    dog.stop()
    pose = dog.status().pose
    halted = [round(pose[id], 2) for id in DRIVER.LEGS]
    assert soon(lambda: hw.legs.last() == halted, within_s=0.2)
    clock.sleep(1.0)
    time.sleep(0.1)
    assert hw.legs.last() == halted


def test_stop_cuts_the_sound(dog, clock):
    mixer = dog._mixer
    dog.run("howl", {})
    assert mixer.played == 1 and "voice" in dog.status().moving
    clock.sleep(0.5)
    dog.stop()
    assert dog.status().moving == frozenset()
    assert soon(lambda: mixer.stopped >= 1)


def test_a_sound_of_its_own_is_played_through_the_same_mixer(dog, clock):
    dog.play(Sound(b"\x00\x00" * 8000, 16000))  # half a second
    assert dog._mixer.played == 1 and "voice" in dog.status().moving
    clock.sleep(0.6)
    assert "voice" not in dog.status().moving


def test_touch_and_the_sound_bearing_are_polled(dog, clock):
    hw = dog._dog
    hw.touch("RS")
    assert soon(lambda: dog.sense("touch") == {"pad": "front", "stroke": "back"})
    hw.touch("N")
    clock.sleep(DRIVER.TOUCH_HOLD_S + 0.1)
    assert dog.sense("touch") == {"pad": None, "stroke": None}
    hw.sound_from(47)
    assert soon(lambda: dog.sense("ears") == {"deg": 40})
    clock.sleep(DRIVER.BEARING_HOLD_S + 0.1)
    assert dog.sense("ears") == {"deg": None}


def test_distance_balance_and_the_cell_read_in_their_units(dog):
    hw = dog._dog
    hw.hand(35.0)
    assert dog.sense("distance") == {"m": 0.35}
    hw.hand(None)  # no echo: the library's -1
    assert dog.sense("distance") == {"m": None}
    hw.tip(roll=3.0, pitch=-50.0)
    reading = dog.sense("balance")
    assert reading["roll_deg"] == 3.0 and reading["pitch_deg"] == -50.0
    assert dog.status().upright is False
    hw.tip()
    assert dog.status().upright is True
    hw.cell(7.6)
    assert soon(lambda: dog.sense("cell")["v"] == 7.6, within_s=2.5)
    assert dog.sense("cell")["percent"] == 60.0


def test_connect_waits_a_little_for_the_balance_sensors_first_reading(clock, monkeypatch):
    """The library's balance thread finds its own level first, and has no roll or pitch until it has."""
    real = STANDIN.Pidog.__init__

    def late(self):
        real(self)
        del self.pitch, self.roll

        def found_level():
            time.sleep(0.3)
            self.pitch, self.roll = 0.0, 0.0

        threading.Thread(target=found_level, daemon=True).start()

    monkeypatch.setattr(STANDIN.Pidog, "__init__", late)
    d = W.driver(standin=True, clock=clock)
    d.connect()
    try:
        assert d.sense("balance")["pitch_deg"] == 0.0
    finally:
        d.close()


def test_its_eye_and_its_ear_are_opened_only_when_first_used(dog):
    assert dog._eye is None and dog._ear is None
    frame = dog.sense("eye")
    assert frame["format"] == "jpeg" and frame["frame"].startswith(b"\xff\xd8")
    assert dog._ear is None
    heard = dog.hear()
    assert isinstance(heard, Sound) and heard.rate_hz == 16000


def test_lights_show_a_manner(dog):
    dog.light(Manner((255, 0, 0), "pulse", 2.0))
    assert dog._dog.rgb_strip.mode == ("boom", [255, 0, 0], 2.0, 1)
    dog.light(Manner((255, 0, 0), "dark", 1.0))
    assert dog._dog.rgb_strip.mode[:2] == ("monochromatic", "black")


def test_close_settles_it_and_lets_every_part_go(dog, clock):
    hw = dog._dog
    dog.move({"lf_upper": 0.0, "tail": 40.0}, 200)
    clock.sleep(0.3)
    dog.close()
    assert hw.legs.last() == [LIE[id] for id in DRIVER.LEGS] and hw.tail.last() == [0.0]
    assert hw.exit_flag and hw.rgb_strip.closed and hw.dual_touch.closed and hw.ears.closed
    assert all(not t.is_alive() for t in threading.enumerate() if t.name in ("body-motion", "body-senses"))


def test_it_refuses_a_system_that_is_not_64_bit(monkeypatch):
    monkeypatch.setattr(DRIVER.platform, "machine", lambda: "armv7l")
    d = W.driver(clock=StepClock())
    with pytest.raises(RuntimeError, match="64-bit"):
        d.connect()


def test_without_the_library_it_says_where_to_bring_it_in(monkeypatch):
    monkeypatch.setattr(DRIVER.platform, "machine", lambda: "aarch64")
    monkeypatch.setitem(sys.modules, "pidog", None)  # as on a computer without it
    d = W.driver(clock=StepClock())
    with pytest.raises(RuntimeError, match="SunFounder's library is not on this computer"):
        d.connect()


def test_a_pin_still_claimed_is_said_plainly(monkeypatch):
    def claimed():
        raise OSError("GPIO busy")

    monkeypatch.setattr(STANDIN, "Pidog", claimed)
    d = W.driver(standin=True, clock=StepClock())
    with pytest.raises(RuntimeError, match="a pin is still claimed"):
        d.connect()


def test_every_gait_the_sheet_names_is_one_of_its_routines_and_lasts_what_the_sheet_says():
    d = W.driver(standin=True, clock=StepClock())
    d.connect()
    try:
        stand = dict(W.sheet.posture("stand").pose)
        for action in W.sheet.actions:
            if action.does.form != "native":
                continue
            assert action.does.native in d.natives
            routine = DRIVER.ROUTINES[action.does.native]
            if isinstance(routine, DRIVER.Gait):
                assert action.ms == d.routine_ms(action.does.native, stand), action.name
    finally:
        d.close()


# ------------------------------------------------------------------------------------- its senses and reflexes


def test_its_balance_says_how_hard_it_is_pressed_down_and_its_processor_how_warm(dog):
    assert dog.sense("balance")["up_g"] == 1.0
    dog._dog.lift(1.3)
    assert dog.sense("balance")["up_g"] == 1.3
    dog._dog.warm(71.5)
    assert dog.sense("warmth") == {"c": 71.5}
    assert soon(lambda: dog.status().heat_c == 71.5, within_s=2.5)


@pytest.fixture
def program(clock):
    from embodied.basal_ganglia.gate import AskFirst
    from embodied.basal_ganglia.repertoire import Repertoire
    from embodied.program import BodyProgram
    from embodied.senses.feel import Senses

    d = W.driver(standin=True, clock=clock)
    d.connect()
    prog = BodyProgram(W.sheet, Checked(W.sheet, d), Repertoire(W.sheet, d.natives), asker=AskFirst(clock=clock), clock=clock)
    yield prog, Senses(prog), d._dog
    d.close()


def ended(handles, within_s=5.0):
    return [h.wait(within_s) for h in handles]


def test_picked_up_it_stops_turns_roam_off_and_flies(program, clock):
    prog, senses, hw = program
    prog.gate.set_roam(True)
    for g in (1.0, 1.3, 0.7):
        hw.lift(g)
        found = senses.poll()
        clock.sleep(0.05)
    assert [e.name for e in found] == ["PICKED_UP"] and not prog.gate.roam
    reflex, handles = senses.reflexes.done[-1]
    assert reflex == "picked_up" and [h.name for h in handles] == ["FLY", "WAG", "WHOOP"]
    assert all(d is not None and d.ran for d in ended(handles))
    assert prog.engine.posture == "flying"


def test_put_down_it_stands(program, clock):
    prog, senses, hw = program
    for g in [1.3, 0.7, 1.3] + [1.0] * 15:
        hw.lift(g)
        senses.poll()
        clock.sleep(0.05)
    names = [r for r, _ in senses.reflexes.done]
    assert names == ["picked_up", "put_down"]
    assert all(d is not None and d.ran for d in ended(senses.reflexes.done[-1][1]))
    assert prog.engine.posture == "stand"


def test_patted_its_lights_warm_and_it_nods_and_wags(program, clock):
    prog, senses, hw = program
    hw.touch("RS")
    assert soon(lambda: any(e.name == "PATTED" for e in senses.poll()))
    reflex, handles = senses.reflexes.done[-1]
    assert reflex == "patted" and [h.name for h in handles] == ["NOD", "WAG"]
    assert hw.rgb_strip.mode[0] != "breath" or hw.rgb_strip.mode[1] != "black"  # the lights took a manner


def test_a_low_cell_is_stop_and_it_lies_down(program, clock):
    prog, senses, hw = program
    hw.cell(6.7)

    def a_second_on():
        clock.sleep(1.0)  # the loop reads the status once a second
        senses.poll()
        return prog.watch.low

    assert soon(a_second_on, within_s=3.0)
    assert ("cell" in [s for _, s in prog.reflex.pulls]) and prog.gate.low_cell


# ------------------------------------------------------------------------------------------------ its frame


def test_its_frame_puts_every_foot_where_the_librarys_own_leg_model_puts_it():
    """The sheet's frame is the library's leg geometry written as links: for every frame of every gait, and for
    STAND, working the feet out of the sheet's frame gives back the foot positions the library began from."""
    figure = wrapper.load(FOLDER.parent / "sim").module("figure")
    frame = W.sheet.frame
    assert frame is not None
    hips = {link.id: link.at_m for link in frame.links if link.parent == "body"}
    legs = ("lf", "rf", "lh", "rh")  # the library's order of the legs
    sets = [[[-15, 95], [-15, 95], [5, 90], [5, 90]]]  # STAND, as the library's action table gives it
    for gait in (STANDIN.Walk(1, 0), STANDIN.Walk(-1, 0), STANDIN.Walk(1, -1), STANDIN.Walk(1, 1), STANDIN.Trot(1, 0)):
        sets += gait.get_coords()
    checked = 0
    for coords in sets:
        pose = dict(zip(DRIVER.LEGS, STANDIN.legs_angle_calculation(coords)))
        feet = {line["id"]: line["b"] for line in figure.skeleton(frame, pose) if line["foot"]}
        for leg, (y, z) in zip(legs, coords):
            hip, foot = hips[f"{leg}_upper"], feet[f"{leg}_lower"]
            # the library's y runs backward and its z down, in millimetres; a leg the library cannot reach it bends
            reach = (y * y + z * z) ** 0.5
            if not (STANDIN.FOOT - STANDIN.LEG) < reach < (STANDIN.FOOT + STANDIN.LEG):
                continue
            assert foot[0] - hip[0] == pytest.approx(-y / 1000.0, abs=1e-6)
            assert foot[2] - hip[2] == pytest.approx(-z / 1000.0, abs=1e-6)
            assert foot[1] == pytest.approx(hip[1], abs=1e-9)  # a leg swings in its own plane
            checked += 1
    assert checked > 700


def test_its_head_gives_the_idle_layer_a_glance_a_sway_and_a_breath():
    from embodied.cerebellum.idle import Idle

    idle = Idle(W.sheet)
    assert (idle.glance, idle.sway, idle.breath) == ("head_yaw", "head_roll", "head_pitch")
