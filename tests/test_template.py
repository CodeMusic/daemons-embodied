"""The wrapper to copy (wrappers/_template), and the page that says how a body is added."""

from __future__ import annotations

import shutil

import pytest
import yaml

import bodies
from embodied import sheet as sheets
from embodied import wrapper
from embodied.clock import StepClock
from embodied.driver import CALLS, BaseDriver, offers
from embodied.sheet import Refused
from tools import bodycheck

TEMPLATE = bodies.WRAPPERS / "_template"
PAGE = bodies.ROOT / "docs" / "adding-a-body.md"

SHEET_KEYS = (
    "body",
    "name",
    "shape",
    "maker",
    "joints",
    "senses",
    "voice",
    "lights",
    "postures",
    "settle",
    "limits",
    "frame",
    "actions",
    "reflexes",
)
ACTION_KEYS = ("name", "also", "says", "origin", "uses", "from", "to", "flows", "class", "finish", "takes", "does", "knows")


def test_the_template_reads_and_loads_on_any_computer():
    assert sheets.problems(TEMPLATE) == []
    w = wrapper.load(TEMPLATE)
    assert issubclass(w.driver_class, BaseDriver)
    assert w.driver_class.hardware  # it stands for a real body: the tests never take it for one they can run
    driver = w.driver()
    assert [call for call in CALLS if not offers(driver, call)] == []  # each of the eleven is there to be written
    assert not offers(driver, "command")


def test_the_template_is_not_one_of_the_bodies_the_tests_run():
    assert TEMPLATE in bodies.folders()
    assert all(w.folder != TEMPLATE for w in bodies.without_hardware())


def test_its_sheet_holds_every_key_and_every_kind_of_sense():
    text = (TEMPLATE / "sheet.yaml").read_text(encoding="utf-8")
    raw = yaml.safe_load(text)
    assert sorted(raw) == sorted(SHEET_KEYS)
    for kind in sheets.SENSE_KINDS:
        assert kind in text, f"the sheet does not show a sense of the kind {kind}"
    for key in ("tilt_deg", "hold_s", "rest_ratio", "stop_ms"):
        assert key in text
    assert "DEGREES" in text and "METRES" in text


def test_its_first_action_holds_every_key_of_a_record():
    raw = yaml.safe_load((TEMPLATE / "actions" / "raise.yaml").read_text(encoding="utf-8"))
    assert sorted(raw) == sorted(ACTION_KEYS)
    text = (TEMPLATE / "actions" / "raise.yaml").read_text(encoding="utf-8")
    for form in ("keyframes", "native", "generator"):
        assert form in text


def test_its_actions_lead_from_where_it_settles_to_every_posture_and_back():
    sheet = sheets.read(TEMPLATE)
    for posture in sheet.postures:
        assert bodycheck._way(sheet, sheet.settle, posture.name) is not None
        assert bodycheck._way(sheet, posture.name, sheet.settle) is not None


def test_its_driver_refuses_by_its_own_range_before_anything_else_is_written():
    w = wrapper.load(TEMPLATE)
    driver = w.driver()
    joint = w.sheet.joints[0]
    for target in (joint.min - 1, joint.max + 1, float("nan"), True, "far"):
        with pytest.raises(Refused):
            driver.move({joint.id: target}, 100)
    with pytest.raises(Refused):
        driver.move({"no_such_joint": 0}, 100)
    with pytest.raises(Refused):
        driver.move({}, 100)
    with pytest.raises(Refused):
        driver.move({joint.id: joint.rest}, 0)
    with pytest.raises(NotImplementedError):
        driver.move({joint.id: joint.rest}, 100)  # allowed, and not written yet
    with pytest.raises(Refused):
        driver.run("anything_at_all", {})
    with pytest.raises(Refused):
        driver.sense("no_such_sense")


def test_what_is_not_written_says_so():
    driver = wrapper.load(TEMPLATE).driver()
    for call in ("connect", "close", "status", "stop", "settle", "hear"):
        with pytest.raises(NotImplementedError, match=rf"{call}\(\) is not written yet"):
            getattr(driver, call)()


def test_a_fresh_copy_fails_the_body_check_at_the_first_thing_to_write(tmp_path):
    folder = tmp_path / "newbody"
    shutil.copytree(TEMPLATE, folder, ignore=shutil.ignore_patterns("__pycache__"))
    report = bodycheck.check(folder, bodycheck.DRY, StepClock())
    first = report.item("sheet")
    assert first.outcome == bodycheck.FAIL
    assert first.notes == ("connect() failed: NotImplementedError: connect() is not written yet",)
    assert report.item("stop").outcome == bodycheck.NOT_RUN and not report.passed


def test_no_wrapper_uses_the_body_programs_check_for_its_own():
    """The driver's rule 2: the two range checks are kept in two places, and share no code."""
    for folder in bodies.folders():
        for file in folder.rglob("*.py"):
            assert "check_move" not in file.read_text(encoding="utf-8"), f"{file} leans on the body program's check"


def test_every_driver_loads_on_a_computer_without_its_makers_library():
    """A driver brings its maker's library in inside connect(), so its sheet reads and the tests run anywhere."""
    for folder in bodies.folders():
        wrapper.load_driver(folder)


def test_the_page_on_adding_a_body_says_the_five_steps():
    page = PAGE.read_text(encoding="utf-8")
    assert "DRAFT" in page
    for step in ("## 1. ", "## 2. ", "## 3. ", "## 4. ", "## 5. "):
        assert step in page
    for needle in ("wrappers/_template", "sheet.yaml", "driver.py", "tools.bodycheck", "--live", "32 by 32"):
        assert needle in page
    for _, says in bodycheck.ITEMS[:4]:
        assert says.replace("stop()", "`stop()`") in page  # the page and the check say the same lines
