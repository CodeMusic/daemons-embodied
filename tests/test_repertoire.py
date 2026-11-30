"""The repertoire (embodied/basal_ganglia/repertoire.py): checked whole at start, found by any spelling, postures
walked the quickest way, and trust kept in a ledger of the body's own."""

from __future__ import annotations

import dataclasses
import json
from datetime import datetime, timezone

import pytest

import bodies
from conftest import write_body
from embodied import sheet as sheets
from embodied.basal_ganglia.repertoire import CLEAN_TO_TRUST, Ledger, Repertoire, RepertoireError

WHEN = datetime(2026, 11, 30, 18, 0, tzinfo=timezone.utc)


def made(tmp_path, good, good_actions, **kw):
    sheet = sheets.read(write_body(tmp_path / "b", good, good_actions))
    return Repertoire(sheet, natives={"wave"}, **kw)


def test_every_body_here_is_whole_with_its_own_drivers_routines():
    for w in bodies.without_hardware() + bodies.with_standin():
        r = Repertoire(w.sheet, w.driver_class.natives)
        assert len(r.actions) == len(w.sheet.actions)
        for posture in w.sheet.postures:
            assert r.way(w.sheet.settle, posture.name) is not None


def test_any_spelling_finds_an_action(tmp_path, good, good_actions):
    good_actions["RAISE"]["also"] = ["LIFT_ARM"]
    r = made(tmp_path, good, good_actions)
    for name in ("RAISE", "raise", "lift arm", "Lift-Arm", " lift_arm "):
        assert r.action(name).name == "RAISE"
    assert r.action("fly") is None and r.action(None) is None


def test_what_cannot_be_run_stops_the_start_and_every_problem_is_said(tmp_path, good, good_actions):
    good_actions["RAISE"]["does"] = {"generator": "reach", "with": {"stride": 2}}
    good_actions["RAISE"]["knows"] = {"ms": 900}
    sheet = sheets.read(write_body(tmp_path / "b", good, good_actions))
    with pytest.raises(RepertoireError) as e:
        Repertoire(sheet, natives=set())
    assert e.value.problems == [
        "RAISE: nothing in the body program plays the generator 'reach'",
        "WAVE: 'wave' is not one of the driver's routines",
    ]


def test_an_action_that_starts_where_nothing_leads_stops_the_start(tmp_path, good, good_actions):
    good_actions["WAVE"]["from"] = "up"
    del good_actions["RAISE"]  # the only way up
    with pytest.raises(RepertoireError, match="WAVE: no way from 'down' to where it starts"):
        made(tmp_path, good, good_actions)


def test_a_posture_is_reached_the_quickest_way(tmp_path, good, good_actions):
    slow = dict(good_actions["RAISE"], name="HEAVE", does={"keyframes": [{"ms": 5000, "pose": {"shoulder": 60, "elbow": 90}}]})
    good_actions["HEAVE"] = slow
    r = made(tmp_path, good, good_actions)
    assert [a.name for a in r.way("down", "up")] == ["RAISE"]
    assert r.way("up", "up") == [] and r.way("up", "down") is None


def test_an_untrusted_action_is_not_walked_until_ten_clean_runs_with_a_person_watching(tmp_path, good, good_actions):
    good_actions["RAISE"]["origin"] = "tried"
    good_actions["WAVE"]["from"] = "down"
    r = made(tmp_path, good, good_actions)
    assert not r.trusted("RAISE") and r.way("down", "up") is None
    r.ran("RAISE", clean=False, watched=True, when=WHEN)
    r.ran("RAISE", clean=True, watched=False, when=WHEN)
    for _ in range(CLEAN_TO_TRUST - 1):
        r.ran("RAISE", clean=True, watched=True, when=WHEN)
    assert not r.trusted("RAISE")
    r.ran("RAISE", clean=True, watched=True, when=WHEN)
    assert r.trusted("RAISE") and [a.name for a in r.way("down", "up")] == ["RAISE"]
    s = r.ledger.of("RAISE")
    assert (s.runs, s.clean, s.watched_clean) == (CLEAN_TO_TRUST + 2, CLEAN_TO_TRUST + 1, CLEAN_TO_TRUST)
    assert s.history == [["2026-11-30T18:00:00+00:00", f"trusted after {CLEAN_TO_TRUST} clean run(s) with a person watching"]]


def test_a_shown_action_is_trusted_once_a_person_has_watched_it_run(tmp_path, good, good_actions):
    good_actions["RAISE"]["origin"] = "shown"
    r = made(tmp_path, good, good_actions)
    assert not r.trusted("RAISE")
    r.ran("RAISE", clean=True, watched=True, when=WHEN)
    assert r.trusted("RAISE")


def test_a_person_may_trust_sooner_pin_and_forget(tmp_path, good, good_actions):
    good_actions["RAISE"]["origin"] = "found"
    r = made(tmp_path, good, good_actions)
    r.trust("RAISE", when=WHEN)
    assert r.trusted("RAISE")
    r.trust("raise", False, when=WHEN)
    assert not r.trusted("RAISE")
    r.pin("WAVE", when=WHEN)
    assert [a.name for a in r.pinned()] == ["WAVE"]
    r.forget("WAVE", when=WHEN)
    assert r.action("WAVE") is None and "WAVE" not in [a.name for a in r.actions] and r.pinned() == []
    assert [w for _, w in r.ledger.of("WAVE").history] == ["pinned", "forgotten"]
    assert [w for _, w in r.ledger.of("RAISE").history] == ["trusted by a person", "trust taken back by a person"]
    with pytest.raises(KeyError):
        r.ran("WAVE", clean=True, watched=True)


def test_the_ledger_is_kept_in_the_bodys_own_file_and_read_back(tmp_path, good, good_actions):
    good_actions["RAISE"]["origin"] = "tried"
    path = tmp_path / "state" / "ledger.json"
    r = made(tmp_path, good, good_actions, ledger=Ledger(path))
    r.ran("RAISE", clean=True, watched=True, when=WHEN)
    r.pin("RAISE", when=WHEN)
    assert json.loads(path.read_text())["actions"]["RAISE"]["watched_clean"] == 1
    assert [p.name for p in path.parent.iterdir()] == ["ledger.json"]  # nothing half written left beside it
    again = Repertoire(r.sheet, natives={"wave"}, ledger=Ledger(path))
    assert again.ledger.of("RAISE").watched_clean == 1 and [a.name for a in again.pinned()] == ["RAISE"]


def test_a_learned_action_joins_the_repertoire_and_may_not_take_a_name(tmp_path, good, good_actions):
    sheet = sheets.read(write_body(tmp_path / "b", good, good_actions))
    raise_ = sheet.action("RAISE")
    learned = dataclasses.replace(raise_, name="REACH", origin="shown", also=("STRETCH_UP",))
    r = Repertoire(sheet, natives={"wave"}, learned=[learned])
    assert r.action("stretch up").name == "REACH" and not r.trusted("REACH")
    with pytest.raises(RepertoireError, match="'RAISE' is already the name"):
        Repertoire(sheet, natives={"wave"}, learned=[dataclasses.replace(raise_, origin="shown")])
    with pytest.raises(RepertoireError, match="origin is shown, tried, found or joined"):
        Repertoire(sheet, natives={"wave"}, learned=[dataclasses.replace(raise_, name="REACH")])
