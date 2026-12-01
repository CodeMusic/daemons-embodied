"""The bench's tool (tools/bench.py): what a person does with a body on the bench before its sheet is trusted.

Run here on the body with no hardware, and on every body that brings a stand-in for its maker's library. No kind of
body is named."""

from __future__ import annotations

import pytest

import bodies
from embodied.clock import StepClock
from tools import bench


@pytest.fixture
def simulated():
    found = bodies.without_hardware()
    assert found
    return found[0]


def opened(w, **options):
    clock = StepClock()
    return bench.Bench(w.folder, {"clock": clock, **options}, clock), clock


def test_report_says_what_answers(simulated):
    b, _ = opened(simulated)
    with b:
        r = b.report()
    assert r["body"] == simulated.sheet.name
    assert set(r["senses"]) == {s.name for s in simulated.sheet.senses}
    assert all(v["ok"] for v in r["senses"].values())
    assert r["joints"] == len(simulated.sheet.joints) and "cell_v" in r["status"]
    lines = bench.report_lines(r)
    for s in simulated.sheet.senses:
        assert any(s.name in line for line in lines)


def test_a_sense_that_fails_is_said_and_the_rest_are_still_read(simulated, monkeypatch):
    b, _ = opened(simulated)
    with b:
        real = b.driver.sense  # the body program's hold cannot be changed; the driver under it can
        first = simulated.sheet.senses[0].name

        def sense(name):
            if name == first:
                raise RuntimeError("it does not answer")
            return real(name)

        monkeypatch.setattr(b.driver, "sense", sense)
        r = b.report()
    assert not r["senses"][first]["ok"] and "it does not answer" in r["senses"][first]["why"]
    assert all(v["ok"] for n, v in r["senses"].items() if n != first)


def test_a_joint_walked_out_until_nobody_stops_it_reaches_the_sheets_own_range(simulated):
    joint = simulated.sheet.joints[0]
    b, _ = opened(simulated)
    with b:
        found = b.range(joint.id, stopped=lambda: False)
        assert b.body.status().pose[joint.id] == pytest.approx(joint.rest, abs=0.01)  # and back at its rest
    assert found == {"min": joint.min, "max": joint.max, "stopped_at": {"min": None, "max": None}}


def test_a_joint_stopped_by_a_person_keeps_a_margin_inside_where_it_was_stopped(simulated):
    joint = simulated.sheet.joints[0]
    b, _ = opened(simulated)
    asked = {"n": 0}

    def stopped():
        asked["n"] += 1
        return asked["n"] in (6, 30)  # once on the way up, once on the way down

    with b:
        found = b.range(joint.id, stopped=stopped, step=2.0)
        status = b.body.status()
    up, down = found["stopped_at"]["max"], found["stopped_at"]["min"]
    assert up is not None and down is not None and down < joint.rest < up
    assert found["max"] == pytest.approx(up - bench.MARGIN_DEG) and found["min"] == pytest.approx(down + bench.MARGIN_DEG)
    assert joint.min <= found["min"] < found["max"] <= joint.max
    assert not status.moving and status.pose[joint.id] == pytest.approx(joint.rest, abs=0.01)


def test_no_step_ever_leaves_the_sheets_range_and_an_unknown_joint_is_refused(simulated):
    joint = simulated.sheet.joints[0]
    b, _ = opened(simulated)
    with b:
        sent = []
        real = b.driver.move

        def move(targets, ms):
            sent.extend(targets.values())
            return real(targets, ms)

        b.driver.move = move
        b.range(joint.id, stopped=lambda: False, step=7.0)
        assert min(sent) >= joint.min and max(sent) <= joint.max
        with pytest.raises(ValueError, match="it has no joint"):
            b.range("no_such_joint", stopped=lambda: False)


def test_senses_are_told_only_when_they_change(simulated):
    b, clock = opened(simulated, seed=1)
    with b:
        driver = b.driver
        seen = []
        ticks = {"n": 0}

        def each():
            ticks["n"] += 1
            if ticks["n"] == 3:
                driver.pat("front")
            if ticks["n"] == 5:
                driver.pat(None)

        b.senses(seconds=0.5, only=("touch",), tell=seen.append, each=each)
    assert len(seen) == 3  # untouched, touched, untouched again
    assert "front" in seen[1] and "front" not in seen[2]


def test_each_sound_is_timed_by_how_long_the_voice_is_busy(simulated):
    b, _ = opened(simulated)
    with b:
        timed = b.sounds()
    sounds = [a for a in simulated.sheet.actions if a.klass == "sound"]
    assert sounds and set(timed) == {a.name for a in sounds}
    for a in sounds:
        assert timed[a.name]["sheet_ms"] == a.ms and abs(timed[a.name]["ms"] - a.ms) <= 100


def test_a_soak_plays_rests_and_writes_its_heat_down(simulated):
    b, clock = opened(simulated)
    names = [a.name for a in simulated.sheet.actions if a.klass == "gesture"][:2]
    with b:
        began = clock.now()
        log = b.soak(names, minutes=1.0)
        took = clock.now() - began
    assert 60 <= took < 90
    assert len(log) >= 2 and {row["action"] for row in log} <= set(names)
    assert all({"at_s", "action", "heat_c", "cell_v"} <= set(row) for row in log)
    ratio = simulated.sheet.limits.rest_ratio
    assert all(row["rested_s"] >= row["moved_s"] * ratio - 1e-6 for row in log)
    with pytest.raises(ValueError, match="it has no action"):
        b2, _ = opened(simulated)
        with b2:
            b2.soak(["NO_SUCH_ACTION"], minutes=0.1)


def test_run_by_hand_it_prints_a_report(simulated, capsys):
    clock = StepClock()
    assert bench.main([str(simulated.folder), "report"], clock=clock, options={"clock": clock}) == 0
    out = capsys.readouterr().out
    assert "THE BENCH" in out and simulated.sheet.name in out and "DRAFT" in out


def test_every_body_with_a_stand_in_can_be_put_on_the_bench():
    found = bodies.with_standin()
    assert found
    for w in found:
        b, _ = opened(w, standin=True)
        joint = w.sheet.joints[0]
        with b:
            r = b.report()
            assert all(v["ok"] for v in r["senses"].values()), r
            got = b.range(joint.id, stopped=lambda: False, step=5.0)
            assert (got["min"], got["max"]) == (joint.min, joint.max)
            assert b.sounds()
