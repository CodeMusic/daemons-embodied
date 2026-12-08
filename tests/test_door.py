"""The body's own door (embodied/psychic/door.py) and the body program as a service (tools/bodyd.py)."""

from __future__ import annotations

import json
import os
import secrets
import stat
import urllib.error
import urllib.request

import pytest

import bodies
from embodied.basal_ganglia.gate import AskFirst
from embodied.basal_ganglia.repertoire import Repertoire
from embodied.clock import StepClock
from embodied.driver import Checked
from embodied.program import BodyProgram
from embodied.psychic.door import Door, TimedVoice, loopback, plain
from tools import bodyd

HOME = "127.0.0.1"
HOUSE = "10.0.0.23"


@pytest.fixture
def body():
    w = bodies.without_hardware()[0]
    clock = StepClock()
    driver = w.driver(clock=clock)
    driver.connect()
    checked = Checked(w.sheet, driver)
    prog = BodyProgram(w.sheet, checked, Repertoire(w.sheet, w.driver_class.natives), asker=AskFirst(clock=clock),
                       clock=clock)
    yield prog
    driver.close()


@pytest.fixture
def key():
    return secrets.token_urlsafe(16)  # made for the test, never written down


def post(door, path, data, client=HOME, headers=None, by="person"):
    data = {"by": by, **data} if by else data
    return door.answer("POST", path, client, headers or {}, json.dumps(data).encode())


def _held_and_flowing(rep):
    held = next(a for a in rep.actions if not a.flows and a.ends not in (None, rep.sheet.settle) and a.klass == "gesture")
    flowing = next(a for a in rep.actions if a.flows and a.ends is None and a.klass == "gesture")
    return held, flowing


# ------------------------------------------------------------------------------------------- who is answered


def test_the_body_itself_is_always_answered(body):
    door = Door(body)
    for path in ("/body/sheet", "/body/status", "/body/repertoire"):
        status, _ = door.answer("GET", path, HOME)
        assert status == 200
    assert door.answer("GET", "/body/status", "::1")[0] == 200


def test_the_house_needs_the_body_key(body, key):
    door = Door(body, key=key)
    assert door.answer("GET", "/body/status", HOUSE)[0] == 401
    assert door.answer("GET", "/body/status", HOUSE, {"Authorization": "Bearer " + key[::-1]})[0] == 401
    assert door.answer("GET", "/body/status", HOUSE, {"authorization": "Bearer " + key})[0] == 200
    assert Door(body).answer("GET", "/body/status", HOUSE, {"Authorization": "Bearer "})[0] == 401  # no key at all


def test_anyone_in_the_room_may_stop_it(body):
    door = Door(body)  # no key: the house reaches nothing else
    status, out = door.answer("POST", "/body/stop", HOUSE)
    assert status == 200 and out == {"stopped": True}
    assert body.reflex.pulls[-1][1] == "phone" and body.engine.posture == body.sheet.settle


def test_loopback():
    assert loopback("127.0.0.1") and loopback("::1") and not loopback("10.0.0.2") and not loopback("nonsense")


# ------------------------------------------------------------------------------------------------- routes


def test_the_sheet_and_the_repertoire_as_json(body):
    door = Door(body)
    _, sheet = door.answer("GET", "/body/sheet", HOME)
    assert sheet["body"] == body.sheet.body and "folder" not in sheet
    json.dumps(sheet)
    _, rep = door.answer("GET", "/body/repertoire", HOME)
    names = [a["name"] for a in rep["actions"]]
    assert names == [a.name for a in body.repertoire.actions] and all(a["trusted"] for a in rep["actions"])


def test_status_says_posture_who_is_in_it_and_what_it_is_doing(body):
    _, s = Door(body, daemon="A DAEMON").answer("GET", "/body/status", HOME)
    assert s["posture"] == body.sheet.settle and s["in"] == "A DAEMON" and s["doing"] == []
    assert s["roam"] is False and s["saying"] is False


def test_do_goes_through_the_gate(body):
    held, _ = _held_and_flowing(body.repertoire)
    door = Door(body)
    status, out = post(door, "/body/do", {"name": held.name.lower()})
    assert status == 200 and out["ran"] and out["outcome"] == "gone" and out["name"] == held.name
    assert body.engine.posture == held.ends
    status, out = post(door, "/body/do", {"name": "FLY_TO_THE_MOON"})
    assert status == 200 and not out["ran"] and out["outcome"] == "dropped"
    assert body.gate.log.recent[-1]["name"] == "FLY_TO_THE_MOON"


def test_bad_requests_are_refused_before_the_gate(body):
    door = Door(body)
    assert door.answer("POST", "/body/do", HOME, {}, b"{not json")[0] == 400
    assert door.answer("POST", "/body/do", HOME, {}, b"[1, 2]")[0] == 400
    assert post(door, "/body/do", {"name": ""})[0] == 400
    assert post(door, "/body/do", {"name": "WAG", "args": {"times": True}})[0] == 400
    assert post(door, "/body/do", {"name": "WAG", "args": [1]})[0] == 400
    assert door.answer("POST", "/body/do", HOME, {}, b"x" * 20000)[0] == 413
    assert door.answer("GET", "/body/do", HOME)[0] == 405
    assert door.answer("GET", "/rover/action", HOME)[0] == 404
    assert body.gate.log.recent == []  # none of them reached the gate


def test_say_performs_a_line(body):
    held, flowing = _held_and_flowing(body.repertoire)
    door = Door(body)
    status, out = post(door, "/body/say", {"line": f"{{curious}} Watch. {{{held.name}}} And {{{flowing.name}}} this. {{FLY}}"})
    assert status == 200
    assert out["said"] == ["Watch.", "And", "this."]  # an action splits the words where it is written and out["done"] == [held.name, flowing.name]
    assert out["dropped"] == ["{FLY}"] and out["cut"] is False and out["asked"] is None
    assert body.feeling.arousal == pytest.approx(0.5)
    assert post(door, "/body/say", {"line": "   "})[0] == 400


def test_the_timed_voice_takes_its_time_and_can_be_cut():
    clock = StepClock()
    voice = TimedVoice(clock, rate=10)
    assert voice.say("one two.") == "one two." and clock.now() == pytest.approx(0.8, abs=0.06)
    voice2 = TimedVoice(StepClock())
    original = voice2._clock.sleep

    def sleep(s):
        original(s)
        voice2.cut()

    voice2._clock.sleep = sleep
    assert voice2.say("a long line that is cut") == ""


def test_plain_makes_records_json():
    from dataclasses import dataclass
    from pathlib import Path

    @dataclass
    class R:
        a: frozenset
        b: Path
        c: float
        folder: str = "kept out"

    assert plain(R(frozenset({"y", "x"}), Path("/p"), float("nan"))) == {"a": ["x", "y"], "b": "/p", "c": None}


# ---------------------------------------------------------------------------------------- on a real port


def test_the_door_on_a_port(body):
    held, _ = _held_and_flowing(body.repertoire)
    server = Door(body).serve(HOME, 0)
    try:
        host, port = server.server_address[:2]
        with urllib.request.urlopen(f"http://{host}:{port}/body/status", timeout=5) as r:
            assert json.loads(r.read())["posture"] == body.sheet.settle
        req = urllib.request.Request(f"http://{host}:{port}/body/do", data=json.dumps({"name": held.name, "by": "person"}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            assert json.loads(r.read())["ran"]
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(f"http://{host}:{port}/nowhere", timeout=5)
        assert e.value.code == 404
    finally:
        server.shutdown()
        server.server_close()


# ------------------------------------------------------------------------------------------- the service


def test_the_service_starts_settled_and_closes_settled(tmp_path):
    w = bodies.without_hardware()[0]
    clock = StepClock()
    service = bodyd.start(w.folder, tmp_path / "state", HOME, 0, {"clock": clock}, clock=clock, senses=False)
    try:
        assert service.program.engine.posture == w.sheet.settle
        assert not (tmp_path / "state" / bodyd.KEY_FILE).exists()  # this computer only: no key is made
        held, _ = _held_and_flowing(service.program.repertoire)
        assert service.program.do(held.name, by="person").wait(10).ran
    finally:
        service.close()
    assert service.program.engine.posture == w.sheet.settle
    assert (tmp_path / "state" / "gate.jsonl").is_file()


def test_opened_to_the_house_it_makes_its_key_for_this_user_alone(tmp_path, capsys):
    w = bodies.without_hardware()[0]
    clock = StepClock()
    service = bodyd.start(w.folder, tmp_path / "state", "0.0.0.0", 0, {"clock": clock}, clock=clock, senses=False)
    try:
        path = tmp_path / "state" / bodyd.KEY_FILE
        key = path.read_text().strip()
        assert len(key) >= 32 and stat.S_IMODE(os.stat(path).st_mode) == 0o600
        assert key not in capsys.readouterr().out
        assert bodyd.key_in(tmp_path / "state", make=True) == key  # kept, never remade
    finally:
        service.close()


def test_no_house_without_a_state_folder_for_its_key():
    w = bodies.without_hardware()[0]
    with pytest.raises(SystemExit):
        bodyd.start(w.folder, None, "0.0.0.0", 0, {"clock": StepClock()}, senses=False)


def test_main_runs_until_it_is_told_to_stop(tmp_path):
    w = bodies.without_hardware()[0]
    assert bodyd.main([str(w.folder), "--state", str(tmp_path / "s"), "--port", "0"], wait=lambda done: None) == 0


# --------------------------------------------------------------------------------- STOP, in the middle of a line


class StoppedAtItsFirstWords:
    """A voice: while its first sentence is being said, a hand is held on the body."""

    def __init__(self, program):
        self.program, self.said, self.cuts = program, [], 0

    def say(self, text):
        self.said.append(text)
        if len(self.said) == 1:
            self.program.reflex.pull("touch")
        return text

    def duck(self, level):
        pass

    def cut(self):
        self.cuts += 1


def test_stop_ends_the_whole_line_not_only_the_beat_it_came_in(body):
    held, flowing = _held_and_flowing(body.repertoire)
    voice = StoppedAtItsFirstWords(body)
    door = Door(body, voice=voice)
    status, out = post(door, "/body/say", {"line": f"One. {{{held.name}}} Two. {{{flowing.name}}} Three."})
    assert status == 200 and out["cut"]
    assert voice.said == ["One."] and voice.cuts == 1  # speech is cut by STOP from any source
    assert out["done"] == [] and body.gate.log.recent == []  # and nothing after it moves the body
    assert body.engine.posture == body.sheet.settle
    status, out = post(door, "/body/say", {"line": f"Again. {{{held.name}}}"})  # the next line is performed
    assert out["said"] == ["Again."] and out["done"] == [held.name] and not out["cut"]


def test_after_stop_the_body_is_still_until_an_action_runs(body):
    _, flowing = _held_and_flowing(body.repertoire)
    assert not body.still
    body.reflex.pull("phone")
    assert body.still
    assert body.do(flowing.name, by="person").wait(5).ran and not body.still
