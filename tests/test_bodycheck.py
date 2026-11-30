"""The body check (tools/bodycheck.py): a body with no hardware passes it, dry and live, and a body broken in
each way fails the line it should.

The broken bodies are copies of the one with no hardware, each with one thing wrong: its sheet, one action, or a
driver of its own laid over the real one."""

from __future__ import annotations

import shutil
import socket
import textwrap
from pathlib import Path

import pytest
import yaml

import bodies
from embodied.brainstem.fall import Fall
from embodied.clock import StepClock
from embodied.driver import Manner
from tools import bodycheck
from tools.bodycheck import DRY, FAIL, LIVE, NONE, NOT_RUN, PASS

KEYS = [key for key, _ in bodycheck.ITEMS]


@pytest.fixture
def simulated():
    found = bodies.without_hardware()
    assert found, "there is no body without hardware to test against"
    return found[0]


def run(folder, mode, **options):
    """The check, on a clock that moves only when it is slept on."""
    clock = StepClock()
    return bodycheck.check(folder, mode, clock, {"clock": clock, **options})


def outcomes(report) -> dict:
    return {i.key: i.outcome for i in report.items}


def said(report, key) -> str:
    return "\n".join(report.item(key).notes)


def a_copy(simulated, tmp_path, driver: str | None = None) -> Path:
    """The body with no hardware, copied to a folder of its own. `driver` is a class laid over the real one."""
    folder = tmp_path / "broken"
    shutil.copytree(simulated.folder, folder, ignore=shutil.ignore_patterns("__pycache__"))
    if driver is not None:
        (folder / "driver.py").rename(folder / "real.py")
        head = "import socket\nimport threading\nimport time\n\nfrom embodied.driver import BaseDriver\n\nfrom .real import Driver as Real\n\n\n"
        (folder / "driver.py").write_text(head + textwrap.dedent(driver).strip() + "\n")
    return folder


def change_sheet(folder: Path, change) -> None:
    file = folder / "sheet.yaml"
    sheet = yaml.safe_load(file.read_text())
    change(sheet)
    file.write_text(yaml.safe_dump(sheet, sort_keys=False))


def change_action(folder: Path, name: str, change) -> None:
    for file in sorted((folder / "actions").glob("*.yaml")):
        record = yaml.safe_load(file.read_text())
        if record["name"] == name:
            change(record)
            file.write_text(yaml.safe_dump(record, sort_keys=False))
            return
    raise AssertionError(f"it has no action {name}")


def an_action(simulated, form: str, moves: bool = False):
    """One of its actions of this form; with `moves`, one that ends in a posture of its own."""
    return next(a for a in simulated.sheet.actions if a.does.form == form and (a.ends is not None or not moves))


# ------------------------------------------------------------------------------------------- it passes


def test_a_body_with_no_hardware_passes_dry(simulated):
    report = run(simulated.folder, DRY, powered=False)
    assert outcomes(report) == dict.fromkeys(KEYS, PASS), "\n".join(report.lines())
    assert report.passed and report.mode == DRY and report.body == simulated.sheet.name
    assert f"asked {bodycheck.BUSY_STOPS} times while its senses were being read" in said(report, "stop")
    assert "evidence that stop() waits for no other call, and not proof" in said(report, "stop")
    assert "its usual stop() took" in said(report, "stop") and "slowest" not in said(report, "stop")
    assert "only when it is run live" in said(report, "postures")
    assert "nothing reached for the network" in said(report, "network")


def test_a_body_with_no_hardware_passes_live(simulated):
    report = run(simulated.folder, LIVE)
    assert outcomes(report) == dict.fromkeys(KEYS, PASS), "\n".join(report.lines())
    assert report.passed
    assert said(report, "postures") == ""  # live, every ending was asked of the body itself


@pytest.mark.parametrize("mode", [DRY, LIVE])
def test_a_body_with_hardware_passes_on_the_stand_in_for_its_makers_library(mode):
    """A body whose folder brings a stand-in for its maker's library is checked through its own driver, on any
    computer. Its driver is the one that will run on the body; only the library under it is stood in for."""
    found = bodies.with_standin()
    assert found, "no body with hardware brings a stand-in for its library"
    for w in found:
        report = run(w.folder, mode, standin=True)
        assert outcomes(report) == dict.fromkeys(KEYS, PASS), "\n".join(report.lines())


def test_the_report_reads_as_lines(simulated):
    lines = run(simulated.folder, DRY, powered=False).lines()
    assert lines[0].startswith("THE BODY CHECK, dry: ") and "DRAFT" in lines[0]
    assert lines[-1] == "PASSED"
    for _, says in bodycheck.ITEMS:
        assert any(line.strip().endswith(says) for line in lines)


def test_it_is_run_dry_or_live_and_no_other_way(simulated):
    with pytest.raises(ValueError):
        bodycheck.check(simulated.folder, "damp")


def test_every_posture_can_be_reached_by_its_own_actions(simulated):
    sheet = simulated.sheet
    for posture in sheet.postures:
        way = bodycheck._way(sheet, sheet.settle, posture.name)
        assert way is not None
        at = sheet.settle
        for action in way:
            assert at in action.starts
            at = action.ends_in(at)
        assert at == posture.name


# ------------------------------------------------------------------------- the sheet, and its driver


def test_a_sheet_that_does_not_read_fails_and_nothing_else_is_run(simulated, tmp_path):
    folder = a_copy(simulated, tmp_path)

    def in_radians(sheet):
        sheet["joints"][0].update(min=-1.5708, max=1.5708, rest=0.7854)

    change_sheet(folder, in_radians)
    report = run(folder, DRY)
    assert outcomes(report) == {"sheet": FAIL, **dict.fromkeys(KEYS[1:], NOT_RUN)}
    assert "radians" in said(report, "sheet")
    assert not report.passed and report.body == "broken"  # it never learned the body's name
    assert report.lines()[-1] == "DID NOT PASS"


def test_a_folder_that_is_not_a_wrapper_fails(tmp_path):
    report = run(tmp_path / "nothing_here", DRY)
    assert report.item("sheet").outcome == FAIL and not report.passed


def test_a_driver_missing_a_call_its_sheet_needs_fails(simulated, tmp_path):
    folder = a_copy(simulated, tmp_path, "class Driver(Real):\n    sense = BaseDriver.sense\n")
    report = run(folder, DRY)
    assert report.item("sheet").outcome == FAIL
    assert "the sheet needs sense()" in said(report, "sheet")
    assert report.item("stop").outcome == NOT_RUN


def test_a_sense_read_in_other_units_fails(simulated, tmp_path):
    folder = a_copy(
        simulated,
        tmp_path,
        """
        class Driver(Real):
            def sense(self, name):
                reading = dict(super().sense(name))
                if "roll_deg" in reading:
                    return {"roll": 0.01, "pitch": 0.02}  # radians, under names of its own
                return reading
        """,
    )
    report = run(folder, DRY)
    assert report.item("sheet").outcome == FAIL
    assert "has no 'roll_deg'" in said(report, "sheet")


def test_an_option_the_driver_does_not_take_fails(simulated):
    report = run(simulated.folder, DRY, nonsense=1)
    assert report.item("sheet").outcome == FAIL
    assert "did not start" in said(report, "sheet")


def test_a_driver_that_cannot_connect_fails(simulated, tmp_path):
    folder = a_copy(
        simulated,
        tmp_path,
        """
        class Driver(Real):
            def connect(self):
                raise OSError("no such device")
        """,
    )
    report = run(folder, DRY)
    assert report.item("sheet").outcome == FAIL
    assert "connect() failed: OSError: no such device" in said(report, "sheet")


def test_a_driver_that_needs_a_library_this_computer_lacks_is_told_where_to_bring_it_in(simulated, tmp_path):
    folder = a_copy(simulated, tmp_path)
    file = folder / "driver.py"
    first = "from __future__ import annotations\n"
    assert first in file.read_text()
    file.write_text(file.read_text().replace(first, first + "\nimport a_makers_library_nobody_has\n", 1))
    report = run(folder, DRY)
    assert report.item("sheet").outcome == FAIL
    assert "inside connect()" in said(report, "sheet")


# -------------------------------------------------------------------------------------------- actions


def test_an_action_whose_routine_the_driver_does_not_have_fails(simulated, tmp_path):
    action = an_action(simulated, "native")
    folder = a_copy(simulated, tmp_path)
    change_action(folder, action.name, lambda record: record.update(does={"native": "no_such_routine"}))
    report = run(folder, DRY, powered=False)
    assert report.item("actions").outcome == FAIL
    assert f"{action.name}: 'no_such_routine' is not one of the driver's routines" in said(report, "actions")


def test_a_generator_cannot_be_run_yet(simulated, tmp_path):
    action = an_action(simulated, "native")
    folder = a_copy(simulated, tmp_path)
    change_action(folder, action.name, lambda record: record.update(does={"generator": "trot", "with": {"stride": 3}}))
    report = run(folder, DRY, powered=False)
    assert report.item("actions").outcome == FAIL
    assert f"{action.name}: nothing in the body program can run a generator yet" in said(report, "actions")
    assert f"{action.name}: not played" in said(report, "stop")


def test_an_action_that_reaches_outside_the_body_is_never_run(simulated, tmp_path):
    action = an_action(simulated, "native")
    folder = a_copy(
        simulated,
        tmp_path,
        """
        class Driver(Real):
            def run(self, native, args):
                raise AssertionError("it was run")
        """,
    )
    for other in simulated.sheet.actions:
        if other.does.form == "native":
            change_action(folder, other.name, lambda record: record.update({"class": "sends"}))
    report = run(folder, LIVE)
    assert outcomes(report) == dict.fromkeys(KEYS, PASS), "\n".join(report.lines())
    assert f"{action.name}: not played (the check never runs an action that sends)" in said(report, "stop")


def test_a_body_with_no_actions_has_nothing_to_play(simulated, tmp_path):
    folder = a_copy(simulated, tmp_path)
    shutil.rmtree(folder / "actions")
    change_sheet(folder, lambda sheet: sheet.pop("actions"))
    report = run(folder, LIVE)
    assert outcomes(report) == {
        "sheet": PASS,
        "actions": NONE,
        "postures": NONE,
        "stop": NONE,
        "range": PASS,
        "fall": PASS,
        "network": PASS,
    }
    assert report.passed


# ------------------------------------------------------------------------------------------- postures


def test_an_action_whose_keyframes_end_elsewhere_fails_even_dry(simulated, tmp_path):
    action = an_action(simulated, "keyframes", moves=True)
    joint = next(iter(action.does.keyframes[-1].pose))
    folder = a_copy(simulated, tmp_path)

    def end_elsewhere(record):
        record["does"]["keyframes"][-1]["pose"][joint] -= 10

    change_action(folder, action.name, end_elsewhere)
    report = run(folder, DRY, powered=False)
    assert report.item("postures").outcome == FAIL
    assert f"{action.name}, from " in said(report, "postures")
    assert f"its keyframes leave {joint} at" in said(report, "postures")


WANDERS = """
class Driver(Real):
    def run(self, native, args):
        super().run(native, args)
        first = self.sheet.joints[0]
        super().move({first.id: first.min}, 200)  # the routine ends somewhere of its own
"""


def test_a_routine_that_ends_elsewhere_is_found_only_live(simulated, tmp_path):
    first = simulated.sheet.joints[0].id
    folder = a_copy(simulated, tmp_path, WANDERS)
    dry = run(folder, DRY, powered=False)
    assert dry.item("postures").outcome == PASS  # with no power nothing moved, and nothing could be asked
    live = run(folder, LIVE)
    assert live.item("postures").outcome == FAIL
    assert f"it ended with {first} at" in said(live, "postures")


# ----------------------------------------------------------------------------------------------- stop


def test_a_stop_that_halts_nothing_fails(simulated, tmp_path):
    folder = a_copy(simulated, tmp_path, "class Driver(Real):\n    def stop(self):\n        pass\n")
    report = run(folder, LIVE)
    assert report.item("stop").outcome == FAIL
    assert "after stop(), it was still moving" in said(report, "stop")


def test_a_stop_that_takes_longer_than_its_time_fails(simulated, tmp_path):
    folder = a_copy(
        simulated,
        tmp_path,
        """
        class Driver(Real):
            def stop(self):
                time.sleep(0.03)
                super().stop()
        """,
    )
    change_sheet(folder, lambda sheet: sheet["limits"].update(stop_ms=10))
    report = run(folder, LIVE)
    assert report.item("stop").outcome == FAIL
    notes = said(report, "stop")
    assert f"stopped in its middle {bodycheck.STOP_TRIES} times, stop() took" in notes  # asked again, and slow again
    assert "and its time is 10 ms" in notes


def test_one_slow_stop_is_not_held_against_a_driver(simulated, tmp_path):
    """On a busy computer a stop() that does almost nothing is now and then slow, because its thread was not
    given the processor. Asked again in the middle of the same action, the driver is quick, and it passes."""
    folder = a_copy(
        simulated,
        tmp_path,
        """
        class Driver(Real):
            once = True

            def stop(self):
                if type(self).once and threading.current_thread().name == "bodycheck-stop":
                    type(self).once = False
                    time.sleep(0.05)  # as if the thread had been kept waiting for the processor
                super().stop()
        """,
    )
    change_sheet(folder, lambda sheet: sheet["limits"].update(stop_ms=10))
    report = run(folder, LIVE)
    assert report.item("stop").outcome == PASS, "\n".join(report.lines())
    assert "The slow one is taken as this computer's doing" in said(report, "stop")


def test_a_stop_that_is_slow_whenever_something_moves_fails_however_often_it_is_asked(simulated, tmp_path):
    folder = a_copy(
        simulated,
        tmp_path,
        """
        class Driver(Real):
            def stop(self):
                if self.status().moving:
                    time.sleep(0.03)  # it lets what is under way go on a while first
                super().stop()
        """,
    )
    change_sheet(folder, lambda sheet: sheet["limits"].update(stop_ms=10))
    report = run(folder, LIVE)
    assert report.item("stop").outcome == FAIL
    notes = said(report, "stop")
    assert f"stopped in its middle {bodycheck.STOP_TRIES} times" in notes
    assert "taken as this computer's doing" not in notes  # asked again, it was never quick


def test_a_stop_that_fails_ends_the_check(simulated, tmp_path):
    folder = a_copy(
        simulated,
        tmp_path,
        """
        class Driver(Real):
            def stop(self):
                raise RuntimeError("the bus is gone")
        """,
    )
    report = run(folder, LIVE)
    assert report.item("stop").outcome == FAIL
    assert "stop() failed: RuntimeError: the bus is gone" in said(report, "stop")
    assert "the check could not go on" in said(report, "stop")
    assert report.item("fall").outcome == NOT_RUN


def test_a_stop_that_never_returns_does_not_hang_the_check(simulated, tmp_path, monkeypatch):
    monkeypatch.setattr(bodycheck, "RETURN_WITHIN_S", 0.1)
    folder = a_copy(
        simulated,
        tmp_path,
        """
        class Driver(Real):
            def stop(self):
                threading.Event().wait(30)
        """,
    )
    report = run(folder, LIVE)
    assert report.item("stop").outcome == FAIL
    assert "stop() had not returned" in said(report, "stop")
    assert report.item("fall").outcome == NOT_RUN


def test_a_stop_that_waits_its_turn_behind_another_call_fails(simulated, tmp_path):
    """In the middle of an action nothing else is under way, so such a stop() is quick there. It is found when
    stop() is asked while another thread is reading the senses."""
    folder = a_copy(
        simulated,
        tmp_path,
        """
        class Driver(Real):
            turn = threading.Lock()

            def sense(self, name):
                with self.turn:
                    time.sleep(0.02)  # a slow reading, as over a busy wire
                    return super().sense(name)

            def stop(self):
                with self.turn:  # it waits for whatever is being read
                    super().stop()
        """,
    )
    change_sheet(folder, lambda sheet: sheet["limits"].update(stop_ms=4))
    report = run(folder, LIVE)
    assert report.item("stop").outcome == FAIL
    notes = said(report, "stop")
    assert "with its senses being read from another thread, its usual stop() took" in notes
    assert "after stop()" not in notes  # in the middle of each action it halted the body as it should


def test_a_reading_that_fails_when_stop_is_asked_is_found(simulated, tmp_path):
    folder = a_copy(
        simulated,
        tmp_path,
        """
        class Driver(Real):
            asked = 0
            stopping = threading.Event()

            def stop(self):
                type(self).asked += 1
                if type(self).asked > 12:  # past the stops in the middle of its actions
                    self.stopping.set()
                super().stop()

            def sense(self, name):
                if self.stopping.is_set() and threading.current_thread().name == "bodycheck-busy":
                    raise OSError("the wire dropped when it was stopped")
                return super().sense(name)
        """,
    )
    report = run(folder, LIVE)
    assert "a reading failed while stop() was being asked: OSError" in said(report, "stop")


# ---------------------------------------------------------------------------------------------- range


def test_a_driver_with_no_range_of_its_own_fails(simulated, tmp_path):
    folder = a_copy(
        simulated,
        tmp_path,
        """
        class Driver(Real):
            def move(self, targets, ms):
                inside = {}
                for id, angle in targets.items():
                    joint = self.sheet.joint(id)
                    inside[id] = max(joint.min, min(joint.max, angle))  # it bends what it should refuse
                super().move(inside, ms)
        """,
    )
    report = run(folder, DRY, powered=False)
    first = simulated.sheet.joints[0]
    assert report.item("range").outcome == FAIL
    assert f"{first.id}: the driver itself took {first.min - 1:g}" in said(report, "range")
    assert "were not tried" in said(report, "range")


def test_a_driver_that_fails_where_it_should_refuse_fails(simulated, tmp_path):
    folder = a_copy(
        simulated,
        tmp_path,
        """
        class Driver(Real):
            def move(self, targets, ms):
                for id, angle in targets.items():
                    if not self.sheet.joint(id).allows(angle):
                        raise RuntimeError("the servo board said no")
                super().move(targets, ms)
        """,
    )
    report = run(folder, DRY, powered=False)
    assert report.item("range").outcome == FAIL
    assert "the driver itself failed on" in said(report, "range")


# ----------------------------------------------------------------------------------------------- fall


def test_a_reflex_that_does_more_than_stop_fails(simulated, monkeypatch):
    class Eager(Fall):
        def feel(self, reading):
            was = self.fallen
            now = super().feel(reading)
            if now and not was:
                self._body.light(Manner(colour=(255, 0, 0)))
            return now

    monkeypatch.setattr(bodycheck, "Fall", Eager)
    report = run(simulated.folder, LIVE)
    assert report.item("fall").outcome == FAIL
    assert "a fall brought stop(), light(), where the reflex is stop() alone" in said(report, "fall")


def test_a_reflex_that_does_nothing_fails(simulated, monkeypatch):
    class Asleep(Fall):
        def feel(self, reading):
            return False

    monkeypatch.setattr(bodycheck, "Fall", Asleep)
    report = run(simulated.folder, LIVE)
    assert report.item("fall").outcome == FAIL
    assert "a fall brought nothing" in said(report, "fall")
    assert "level again brought nothing" in said(report, "fall")


def test_a_body_that_reads_as_fallen_while_it_rests_fails(simulated, tmp_path):
    folder = a_copy(
        simulated,
        tmp_path,
        """
        class Driver(Real):
            def sense(self, name):
                reading = dict(super().sense(name))
                if "roll_deg" in reading:
                    reading["roll_deg"] = 75.0  # mounted on its side, or never zeroed
                return reading
        """,
    )
    report = run(folder, LIVE)
    assert report.item("fall").outcome == FAIL
    assert "settled and left alone, it reads a tilt of 75 degrees" in said(report, "fall")


def test_a_body_with_no_sense_of_balance_has_no_fall_to_check(simulated, tmp_path):
    folder = a_copy(simulated, tmp_path)

    def no_balance(sheet):
        for name in [n for n, s in sheet["senses"].items() if s["kind"] == "balance"]:
            del sheet["senses"][name]

    change_sheet(folder, no_balance)
    report = run(folder, LIVE)
    assert report.item("fall").outcome == NONE
    assert "no sense of balance" in said(report, "fall")
    assert report.passed


# -------------------------------------------------------------------------------------------- network


def test_a_driver_that_reaches_out_is_refused_and_counted(simulated, tmp_path):
    folder = a_copy(
        simulated,
        tmp_path,
        """
        class Driver(Real):
            def connect(self):
                super().connect()
                for attempt in (lambda: socket.create_connection(("192.0.2.1", 9), timeout=0.2),
                                lambda: socket.getaddrinfo("somewhere.invalid", 80)):
                    try:
                        attempt()
                    except OSError:
                        pass  # it carries on without the network
        """,
    )
    report = run(folder, LIVE)
    assert outcomes(report) == dict.fromkeys(KEYS, PASS), "\n".join(report.lines())
    note = said(report, "network")
    assert "2 outward connection(s) were tried and refused (192.0.2.1:9, somewhere.invalid)" in note
    assert "it passed without them" in note


def test_a_driver_that_cannot_do_without_the_network_fails(simulated, tmp_path):
    folder = a_copy(
        simulated,
        tmp_path,
        """
        class Driver(Real):
            def connect(self):
                socket.create_connection(("192.0.2.1", 9), timeout=0.2)
                super().connect()
        """,
    )
    report = run(folder, LIVE)
    assert report.item("sheet").outcome == FAIL
    assert report.item("network").outcome == FAIL
    assert "it did not pass without them" in said(report, "network")


def test_the_network_is_given_back_when_the_check_is_over(simulated):
    lookup = socket.getaddrinfo
    run(simulated.folder, DRY, powered=False)
    assert socket.getaddrinfo is lookup
    for name in bodycheck._NoNetwork.NAMES:
        assert name not in vars(socket.socket)  # each is the one it inherits again


def test_this_computer_itself_is_not_the_network():
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    try:
        with bodycheck._NoNetwork() as net:
            socket.create_connection(("127.0.0.1", port), timeout=2).close()
            socket.getaddrinfo("localhost", port)
            with pytest.raises(OSError):
                socket.create_connection(("192.0.2.1", 9), timeout=0.2)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                with pytest.raises(OSError):
                    udp.sendto(b"hello", ("192.0.2.1", 9))
                assert udp.connect_ex(("192.0.2.1", 9)) != 0
            assert net.tried == ["192.0.2.1:9", "192.0.2.1:9", "192.0.2.1:9"]
    finally:
        listener.close()


# --------------------------------------------------------------------------------------------- by hand


def test_run_by_hand_it_prints_the_report_and_says_how_it_went(simulated, capsys):
    clock = StepClock()
    code = bodycheck.main([str(simulated.folder), "--option", "powered=false"], clock, {"clock": clock})
    out = capsys.readouterr().out
    assert code == 0
    assert out.startswith("DRY: ") and "PASSED" in out and "Now run it again with --live." in out

    clock = StepClock()
    code = bodycheck.main([str(simulated.folder), "--live"], clock, {"clock": clock})
    out = capsys.readouterr().out
    assert code == 0 and out.startswith("LIVE: it will move.") and "THE BODY CHECK, live: " in out


def test_run_by_hand_a_body_that_does_not_pass_says_so(simulated, capsys):
    clock = StepClock()
    code = bodycheck.main([str(simulated.folder), "--option", "nonsense=1"], clock, {"clock": clock})
    assert code == 1 and "DID NOT PASS" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        bodycheck.main([str(simulated.folder), "--option", "no_equals_sign"])
    with pytest.raises(SystemExit):
        bodycheck.main([str(simulated.folder), "--dry", "--live"])
