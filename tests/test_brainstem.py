"""The fall reflex (embodied/brainstem/fall.py): tilt past the limit halts it, level again it settles."""

from __future__ import annotations

import pytest

from conftest import write_body
from embodied import sheet as sheets
from embodied.brainstem.fall import EASE_DEG, Fall, tilt_of


class Body:
    """All a reflex can reach: it writes down what it is asked."""

    def __init__(self):
        self.asked = []
        self.fails = False

    def stop(self):
        if self.fails:
            raise RuntimeError("the bus is gone")
        self.asked.append("stop")

    def settle(self):
        self.asked.append("settle")


def reading(roll=0.0, pitch=0.0):
    return {"roll_deg": roll, "pitch_deg": pitch, "turn_dps": 0.0}


@pytest.fixture
def sheet(body):
    return sheets.read(body)


def test_tilt_is_how_far_its_up_is_from_the_worlds_up():
    assert tilt_of(0, 0) == 0
    assert tilt_of(90, 0) == pytest.approx(90)
    assert tilt_of(0, -30) == pytest.approx(30)
    assert tilt_of(180, 0) == pytest.approx(180)
    assert 30 < tilt_of(30, 30) < 60  # two leans make a greater one, and less than their sum


def test_within_its_limit_nothing_is_done(sheet):
    hands, limit = Body(), sheet.limits.tilt_deg
    fall = Fall(sheet, hands)
    assert fall.applies
    for pitch in (0, 10, -limit + 1, limit - 0.5):
        assert fall.feel(reading(pitch=pitch)) is False
    assert hands.asked == []


def test_a_fall_stops_it_once_and_level_again_settles_it_once(sheet):
    hands, limit = Body(), sheet.limits.tilt_deg
    fall = Fall(sheet, hands)
    assert fall.feel(reading(roll=limit + 1)) is True
    assert hands.asked == ["stop"]
    for _ in range(5):
        fall.feel(reading(roll=80))  # still on its side: nothing more to do
    assert hands.asked == ["stop"]
    assert fall.feel(reading(roll=limit - EASE_DEG + 1)) is True  # inside the limit, and not yet level
    assert hands.asked == ["stop"]
    assert fall.feel(reading(roll=2)) is False
    assert hands.asked == ["stop", "settle"]
    fall.feel(reading())
    assert hands.asked == ["stop", "settle"]


def test_roll_and_pitch_are_taken_together(sheet):
    hands, limit = Body(), sheet.limits.tilt_deg
    fall = Fall(sheet, hands)
    lean = limit * 0.8  # neither is past the limit alone
    assert tilt_of(lean, lean) > limit
    assert fall.feel(reading(roll=lean, pitch=lean)) is True
    assert hands.asked == ["stop"]


def test_a_reading_that_is_not_numbers_changes_nothing(sheet):
    hands = Body()
    fall = Fall(sheet, hands)
    for bad in (None, "over", {}, {"roll_deg": None, "pitch_deg": 0}, {"roll_deg": float("nan"), "pitch_deg": 0}):
        assert fall.feel(bad) is False
    assert fall.feel({"roll_deg": True, "pitch_deg": 90}) is False  # true is not a number of degrees
    assert hands.asked == []


def test_a_stop_that_fails_is_asked_for_again(sheet):
    hands, limit = Body(), sheet.limits.tilt_deg
    fall = Fall(sheet, hands)
    hands.fails = True
    with pytest.raises(RuntimeError):
        fall.feel(reading(pitch=limit + 10))
    assert fall.fallen is False
    hands.fails = False
    assert fall.feel(reading(pitch=limit + 10)) is True
    assert hands.asked == ["stop"]


def test_a_body_with_no_sense_of_balance_has_no_such_reflex(tmp_path, good):
    del good["senses"]["balance"]
    del good["limits"]["tilt_deg"]
    sheet = sheets.read(write_body(tmp_path / "steady", good))
    hands = Body()
    fall = Fall(sheet, hands)
    assert fall.applies is False
    assert fall.feel(reading(roll=170)) is False
    assert hands.asked == []
