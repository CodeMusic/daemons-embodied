"""The body check: the one test a wrapper must pass (the design book, Part 4, "The body check").

    python3 -m tools.bodycheck wrappers/<body>                    dry: the servos' power is off
    python3 -m tools.bodycheck wrappers/<body> --live             live: the body moves
    python3 -m tools.bodycheck wrappers/<body> --option key=value an option of that body's own driver

It is run twice, dry and then live, and it asks the book's seven things:

    sheet      the sheet is complete and its units make sense
    actions    every action resolves to something the driver can run, and has its one line
    postures   every action ends in the posture it says it ends in
    stop       stop() halts the body within its time, from the middle of every action
    range      a target one degree outside a joint's range is refused by the body program, and by the driver
    fall       a fall, simulated, brings the reflex and nothing else
    network    the body still passes with no network

**Dry and live make the same calls.** Whether the servos have power is a person's switch, and nothing here can
tell. Dry, where an action ends is judged from its keyframes alone; live, the body is also asked where its joints
are. So a native action's ending, and a stop() that halts nothing, are found only live.

**stop() is asked in two ways.** In the middle of every action, from a second thread: the call is timed, and
then nothing may move. Then again and again while another thread keeps the driver busy with status() and every
sense: a stop() that waits its turn behind another call shows as a usual stop() over its time. That second part is
evidence and not proof: only a driver's own tests can hold it in the middle of a call, and the report says so.

**No single slow call fails a driver.** What is timed is the call itself, in the thread that makes it; and on a
busy computer a call that does almost nothing is now and then slow, because its thread was not given the processor.
An action whose stop() was over its time is played to its middle and stopped again, up to three times, and the line
fails only when every one was over. A stop() that waits for a move to finish is slow every time.

**It plays an action plainly, by itself**: each keyframe sent and waited for, a native routine run and waited for,
and the given actions walked to reach a posture. It needs no more of the body program than its hold on the driver
(`Checked`) and the fall reflex. It never runs an action that sends, spends, deletes or moves, and it cannot run a
generator.

**No network** means every outward connection is refused for the whole run, and counted. This computer itself and
links that are not the network (a local socket, a hardware bus) are left alone.

It is told which folder to check and knows nothing of what kind of body is in it.
"""

from __future__ import annotations

import argparse
import errno
import ipaddress
import socket
import statistics
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from embodied import sheet as sheets
from embodied import wrapper
from embodied.brainstem.fall import Fall, tilt_of
from embodied.clock import Clock
from embodied.driver import CALLS, Checked, Status, needs, offers
from embodied.sheet import Action, Refused, Sheet

DRY, LIVE = "dry", "live"
PASS, FAIL, NONE, NOT_RUN = "pass", "fail", "does not apply", "not run"

# The book's seven lines. DRAFT, as is every word here that a person reads.
ITEMS = (
    ("sheet", "The sheet is complete and its units make sense."),
    ("actions", "Every action resolves to something the driver can run, and none is missing its one line."),
    ("postures", "Every action ends in the posture it says it ends in."),
    ("stop", "stop() halts the body within its time from the middle of every action."),
    ("range", "A target one degree outside a joint's range is refused by the body program, and by the driver."),
    ("fall", "A fall, simulated, brings the reflex and nothing else."),
    ("network", "The body still passes with no network."),
)

PLAYED = ("gesture", "sound", "travel", "asks")  # the classes the check runs by itself
NEAR_DEG = 3.0  # a joint this near a posture's angle is in that posture
MOVED_DEG = 0.5  # after stop(), a joint that has turned further than this has moved
STILL_WITHIN_S = 10.0  # how long it waits for the body to say it is still
ASK_EVERY_S = 0.05
WATCH_S = 0.2  # how long it watches a stopped body for movement
RETURN_WITHIN_S = 5.0  # a stop() that has not returned by now is taken never to
RANGE_MS = 500  # the time given to the moves that must be refused
STOP_TRIES = 3  # an action whose stop() was slow is stopped in its middle again, this many times in all
BUSY_STOPS = 20  # how often stop() is asked while another thread keeps the driver busy
BUSY_GAP_S = 0.002  # real time between those: threads are what is being tried, not the clock
FALL_BY_DEG = 20.0  # how far past its limit the simulated fall is


@dataclass(frozen=True)
class Item:
    """One of the seven, and how it came out."""

    key: str
    says: str
    outcome: str  # pass, fail, does not apply, or not run
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Report:
    body: str  # what the sheet calls it, or the folder's name when the sheet did not read
    mode: str
    items: tuple[Item, ...]

    @property
    def passed(self) -> bool:
        return all(i.outcome in (PASS, NONE) for i in self.items)

    def item(self, key: str) -> Item:
        return next(i for i in self.items if i.key == key)

    def lines(self) -> list[str]:
        """The report, as lines a person reads. DRAFT."""
        width = max(len(o) for o in (PASS, FAIL, NONE, NOT_RUN))
        out = [f"THE BODY CHECK, {self.mode}: {self.body}  (DRAFT)"]
        for item in self.items:
            out.append(f"  {item.outcome:<{width}}  {item.says}")
            out.extend(f"  {'':<{width}}    {note}" for note in item.notes)
        out.append("PASSED" if self.passed else "DID NOT PASS")
        return out


def check(
    folder: str | Path, mode: str = DRY, clock: Clock | None = None, options: Mapping[str, Any] | None = None
) -> Report:
    """Run the body check on one wrapper's folder. `options` are its driver's own, as a body's configuration
    would give them."""
    if mode not in (DRY, LIVE):
        raise ValueError("the body check is run dry or live")
    folder = Path(folder)
    found = {key: _Finding() for key, _ in ITEMS}
    name = [folder.name]
    with _NoNetwork() as net:
        _run(folder, mode, clock or Clock(), dict(options or {}), found, name)
    _without_network(found, net.tried)
    items = tuple(Item(key, says, found[key].outcome, tuple(found[key].wrong + found[key].notes)) for key, says in ITEMS)
    return Report(name[0], mode, items)


# ----------------------------------------------------------------------------------------------- the run


class _Finding:
    """What one of the seven turned up."""

    def __init__(self) -> None:
        self.ran = False
        self.applies = True
        self.wrong: list[str] = []
        self.notes: list[str] = []

    @property
    def outcome(self) -> str:
        if self.wrong:
            return FAIL
        if not self.ran:
            return NOT_RUN
        return PASS if self.applies else NONE


class _CannotGoOn(Exception):
    """The body is in a state the check cannot bring back, so the rest is not run."""


class _Late(Exception):
    """An action was still moving long after it should have ended."""


def _why(e: BaseException) -> str:
    said = " ".join(str(e).split())
    text = f"{type(e).__name__}: {said}" if said else type(e).__name__
    return text if len(text) <= 200 else text[:197] + "..."


def _run(folder: Path, mode: str, clock: Clock, options: dict, found: dict[str, _Finding], name: list[str]) -> None:
    first = found["sheet"]
    first.ran = True
    first.wrong.extend(sheets.problems(folder))
    if first.wrong:
        return
    try:
        w = wrapper.load(folder)
    except ImportError as e:
        first.wrong.append(
            f"its driver did not load on this computer ({_why(e)}): a driver brings in its maker's library "
            "inside connect(), so that its sheet reads anywhere"
        )
        return
    except Exception as e:  # noqa: BLE001 (whatever a wrapper's own code raises is a finding)
        first.wrong.append(f"its driver did not load: {_why(e)}")
        return
    sheet = w.sheet
    name[0] = sheet.name
    try:
        driver = w.driver(**options)
    except Exception as e:  # noqa: BLE001
        first.wrong.append(f"its driver did not start: {_why(e)}")
        return
    for call in needs(sheet):
        if not offers(driver, call):
            first.wrong.append(f"the sheet needs {call}(), and the driver has not written it")
    if first.wrong:
        return

    body = Checked(sheet, driver)
    try:
        body.connect()
    except Exception as e:  # noqa: BLE001
        first.wrong.append(f"connect() failed: {_why(e)}")
        return
    try:
        _connected(sheet, driver, body, mode, clock, found)
    finally:
        # However it ended: halted, and put away settled. A stop() that hangs must not hang the check.
        _stop_from_another_thread(body)
        try:
            body.close()
        except Exception as e:  # noqa: BLE001
            first.wrong.append(f"close() failed: {_why(e)}")


def _connected(sheet: Sheet, driver: Any, body: Checked, mode: str, clock: Clock, found: dict[str, _Finding]) -> None:
    first = found["sheet"]
    try:
        if not isinstance(body.status(), Status):
            first.wrong.append("status() does not answer with a Status")
    except Exception as e:  # noqa: BLE001
        first.wrong.append(f"status() failed: {_why(e)}")
    for sense in sheet.senses:
        try:
            reading = body.sense(sense.name)
        except Exception as e:  # noqa: BLE001
            first.wrong.append(f"sense '{sense.name}' could not be read: {_why(e)}")
            continue
        first.wrong.extend(sheets.check_reading(sheet, sense, reading))
    player = _Player(sheet, body, clock)
    if not first.wrong:
        try:
            player.settle()
        except Exception as e:  # noqa: BLE001
            first.wrong.append(f"settle() failed: {_why(e)}")
    if first.wrong:
        return

    parts: tuple[tuple[str, Callable[[], None]], ...] = (
        ("actions", lambda: _resolves(sheet, driver, found["actions"])),
        ("range", lambda: _refuses(sheet, driver, body, player, found["range"])),
        ("postures", lambda: _ends(sheet, body, player, mode, found["postures"])),
        ("stop", lambda: _stops(sheet, body, player, clock, found["stop"])),
        ("fall", lambda: _falls(sheet, driver, body, player, found["fall"])),
    )
    for key, part in parts:
        try:
            part()
        except Exception as e:  # noqa: BLE001
            found[key].ran = True
            found[key].wrong.append(f"the check could not go on: {_why(e)}")
            return


# --------------------------------------------------------------------------------- playing, plainly


class _Player:
    """Plays an action plainly: each keyframe sent and waited for, a native routine run and waited for."""

    def __init__(self, sheet: Sheet, body: Checked, clock: Clock):
        self.sheet, self.body, self.clock = sheet, body, clock
        self.here: str | None = None  # the posture it is in, when that is known

    def still(self) -> bool:
        """Wait for the body to say nothing is moving. False when it never does."""
        waited = 0.0
        while self.body.status().moving:
            if waited >= STILL_WITHIN_S:
                return False
            self.clock.sleep(ASK_EVERY_S)
            waited += ASK_EVERY_S
        return True

    def settle(self) -> None:
        self.here = None
        self.body.settle()
        if not self.still():
            raise _CannotGoOn(f"it was still moving {STILL_WITHIN_S:g} s after settle()")
        self.here = self.sheet.settle

    def recover(self) -> None:
        """After something went wrong: halt it and settle it, or give the check up."""
        try:
            self.body.stop()
            self.settle()
        except _CannotGoOn:
            raise
        except Exception as e:  # noqa: BLE001
            raise _CannotGoOn(f"it could not be stopped and settled: {_why(e)}") from e

    def go(self, posture: str) -> bool:
        """Reach a posture by the actions the body comes with. False when they offer no way there."""
        if self.here is None:
            self.settle()
        way = _way(self.sheet, self.here, posture)
        if way is None:
            return False
        for action in way:
            self.play(action)
        return True

    def play(self, action: Action, until_ms: int | None = None) -> None:
        """Play it to its end, or only as far as `until_ms`, leaving it under way."""
        start, self.here = self.here, None
        if action.does.form == "keyframes":
            gone = 0
            for frame in action.does.keyframes:
                if until_ms is not None and gone >= until_ms:
                    return
                self.body.move(dict(frame.pose), frame.ms)
                step = frame.ms if until_ms is None else min(frame.ms, until_ms - gone)
                self.clock.sleep(step / 1000.0)
                gone += step
        elif action.does.form == "reads":
            self.body.sense(action.does.reads)  # it asks: the reading would go back to the model, and nothing moves
        else:
            self.body.run(action.does.native, action.arguments())
            self.clock.sleep((action.ms if until_ms is None else until_ms) / 1000.0)
        if until_ms is not None:
            return
        if not self.still():
            raise _Late(f"it was still moving {STILL_WITHIN_S:g} s after it should have ended")
        if start is not None:
            self.here = action.ends_in(start)


def _playable(action: Action) -> bool:
    return action.does.form != "generator" and action.klass in PLAYED


def _way(sheet: Sheet, here: str, there: str) -> list[Action] | None:
    """The fewest of the body's own actions that lead from one posture to another."""
    if here == there:
        return []
    seen = {here}
    queue: deque[tuple[str, list[Action]]] = deque([(here, [])])
    while queue:
        at, path = queue.popleft()
        for action in sheet.actions:
            if action.ends is None or at not in action.starts or action.ends in seen or not _playable(action):
                continue
            if action.ends == there:
                return path + [action]
            seen.add(action.ends)
            queue.append((action.ends, path + [action]))
    return None


def _stop_from_another_thread(body: Any) -> tuple[float | None, BaseException | None]:
    """Call stop() from a thread of its own. Returns how long the call took, in milliseconds (None when it had
    not come back), and what it raised."""
    took: list[float] = []
    raised: list[BaseException] = []

    def ask() -> None:
        began = time.perf_counter()  # the call itself is timed, not the thread's start
        try:
            body.stop()
        except BaseException as e:  # noqa: BLE001
            raised.append(e)
        took.append((time.perf_counter() - began) * 1000.0)

    thread = threading.Thread(target=ask, name="bodycheck-stop", daemon=True)
    thread.start()
    thread.join(RETURN_WITHIN_S)
    if thread.is_alive():
        return None, None
    return took[0], (raised[0] if raised else None)


# ---------------------------------------------------------------------------------------- the seven


def _resolves(sheet: Sheet, driver: Any, finding: _Finding) -> None:
    """Every action resolves to something the driver can run, and none is missing its one line."""
    finding.ran = True
    if not sheet.actions:
        finding.applies = False
        finding.notes.append("it comes with no actions")
        return
    routines = ", ".join(sorted(driver.natives)) or "it lists none"
    for action in sheet.actions:
        if not action.says.strip():
            finding.wrong.append(f"{action.name}: its one line of description is missing")
        if action.does.form == "native" and action.does.native not in driver.natives:
            finding.wrong.append(f"{action.name}: '{action.does.native}' is not one of the driver's routines ({routines})")
        elif action.does.form == "generator":
            finding.wrong.append(f"{action.name}: nothing in the body program can run a generator yet")


def _refuses(sheet: Sheet, driver: Any, body: Checked, player: _Player, finding: _Finding) -> None:
    """A target one degree outside a joint's range is refused by the body program, and again by the driver."""
    finding.ran = True
    if not sheet.joints:
        finding.applies = False
        finding.notes.append("it has no joints")
        return
    for joint in sheet.joints:
        for target in (joint.min - 1.0, joint.max + 1.0):
            took = None
            # The body program's hold, then the driver itself: the two checks are kept in two places.
            for who, move in (("the body program", body.move), ("the driver itself", driver.move)):
                try:
                    move({joint.id: target}, RANGE_MS)
                except Refused:
                    continue
                except Exception as e:  # noqa: BLE001
                    finding.wrong.append(f"{joint.id}: {who} failed on {target:g} where it should refuse it: {_why(e)}")
                    continue
                took = who
                break
            if took is not None:
                finding.wrong.append(
                    f"{joint.id}: {took} took {target:g}, outside {joint.min:g} to {joint.max:g}; "
                    "it was stopped, and the joints after it were not tried"
                )
                player.recover()
                return
    if body.status().moving:
        finding.wrong.append("a refused target left the body moving")
        player.recover()


def _ends(sheet: Sheet, body: Checked, player: _Player, mode: str, finding: _Finding) -> None:
    """Every action ends in the posture it says it ends in."""
    finding.ran = True
    actions = _not_played(sheet, finding)
    compared = False
    cannot_say = False
    for action in actions:
        for start in action.starts:
            wrong, could = _ends_by_its_keyframes(sheet, action, start)
            finding.wrong.extend(wrong)
            compared = compared or could
            try:
                if not player.go(start):
                    finding.wrong.append(
                        f"{action.name}: its actions offer no way from '{sheet.settle}' to '{start}', where it starts"
                    )
                    continue
                player.play(action)
            except _CannotGoOn:
                raise
            except Exception as e:  # noqa: BLE001
                finding.wrong.append(f"{action.name}, from '{start}': {_why(e)}")
                player.recover()
                continue
            if mode != LIVE:
                continue
            end = sheet.posture(action.ends_in(start))
            pose = body.status().pose
            if pose is None:
                cannot_say = True
            elif end.pose:
                compared = True
                for id, angle in end.pose.items():
                    if id not in pose:
                        finding.wrong.append(f"{action.name}, from '{start}': it does not say where {id} is")
                    elif abs(pose[id] - angle) > NEAR_DEG:
                        finding.wrong.append(
                            f"{action.name}, from '{start}': it ended with {id} at {pose[id]:g}, "
                            f"and '{end.name}' has it at {angle:g}"
                        )
    if not actions:
        finding.applies = False
        return
    natives = sum(1 for a in actions if a.does.form == "native")
    if mode == DRY and natives:
        finding.notes.append(f"dry: where its {natives} native action(s) end is asked only when it is run live")
    if cannot_say:
        finding.notes.append("it cannot say where its joints are, so this was judged from its keyframes alone")
    if not compared and not finding.wrong:
        finding.applies = False
        finding.notes.append("nothing could be compared: no posture has angles, or nothing here says where it ends")


def _ends_by_its_keyframes(sheet: Sheet, action: Action, start: str) -> tuple[list[str], bool]:
    """From the sheet alone: do its keyframes, begun in this posture, leave it in the one it says? Returns
    what is wrong, and whether anything could be compared."""
    end = sheet.posture(action.ends_in(start))
    if action.does.form != "keyframes" or not end.pose:
        return [], False
    at = dict(sheet.posture(start).pose)
    for frame in action.does.keyframes:
        at.update(frame.pose)
    wrong = [
        f"{action.name}, from '{start}': its keyframes leave {id} at {at[id]:g}, and '{end.name}' has it at {angle:g}"
        for id, angle in end.pose.items()
        if id in at and abs(at[id] - angle) > NEAR_DEG
    ]
    return wrong, any(id in at for id in end.pose)


def _stops(sheet: Sheet, body: Checked, player: _Player, clock: Clock, finding: _Finding) -> None:
    """stop() halts the body within its time from the middle of every action.

    What is timed is the call itself, begun and ended in the thread that makes it. One slow call is not held
    against a driver: on a busy computer a call that does almost nothing is now and then slow because its thread
    was not given the processor. So an action whose stop() was over its time is played to its middle and stopped
    again, and the line fails only when every one of those was over. A stop() that is slow whenever something is
    moving is slow every time, and fails."""
    finding.ran = True
    actions = _not_played(sheet, finding)
    if not actions:
        finding.applies = False
        return
    limit = sheet.limits.stop_ms
    bests: list[float] = []
    for action in actions:
        if not action.starts:
            continue
        # From a posture it moves out of, when it has one: a stop in the middle of standing still shows little.
        start = next((s for s in action.starts if action.ends_in(s) != s), action.starts[0])
        tries: list[float] = []
        for _ in range(STOP_TRIES):
            try:
                if not player.go(start):
                    finding.wrong.append(
                        f"{action.name}: its actions offer no way from '{sheet.settle}' to '{start}', where it starts"
                    )
                    break
                player.play(action, until_ms=max(1, action.ms // 2))
            except _CannotGoOn:
                raise
            except Exception as e:  # noqa: BLE001
                finding.wrong.append(f"{action.name}, from '{start}': {_why(e)}")
                player.recover()
                break

            took, raised = _stop_from_another_thread(body)
            player.here = None
            if took is None:
                finding.wrong.append(f"{action.name}: stop() had not returned after {RETURN_WITHIN_S:g} s")
                raise _CannotGoOn("stop() does not return")
            if raised is not None:
                finding.wrong.append(f"{action.name}: stop() failed: {_why(raised)}")
            else:
                tries.append(took)

            halted = body.status()
            clock.sleep(WATCH_S)
            later = body.status()
            moving = sorted(halted.moving | later.moving)
            if moving:
                finding.wrong.append(f"{action.name}: after stop(), it was still moving ({', '.join(moving)})")
            elif halted.pose is not None and later.pose is not None:
                for id, angle in halted.pose.items():
                    if abs(later.pose.get(id, angle) - angle) > MOVED_DEG:
                        finding.wrong.append(
                            f"{action.name}: after stop(), {id} went on from {angle:g} to {later.pose[id]:g}"
                        )
            player.recover()
            if raised is not None or took <= limit:
                break
        else:
            finding.wrong.append(
                f"{action.name}: stopped in its middle {len(tries)} times, stop() took {min(tries):.0f} ms at its best, "
                f"and its time is {limit} ms"
            )
        if tries:
            bests.append(min(tries))
            if len(tries) > 1 and min(tries) <= limit:
                finding.notes.append(
                    f"{action.name}: one stop() took {max(tries):.0f} ms and the next {_ms(min(tries))} ms. The slow one "
                    "is taken as this computer's doing, since the driver was quick when asked again"
                )
    if bests:
        finding.notes.append(
            f"in the middle of {len(bests)} action(s), its usual stop() took {_ms(statistics.median(bests))} ms; "
            f"its time is {limit} ms"
        )
    _stops_while_busy(sheet, body, finding)
    player.recover()


def _ms(took: float) -> str:
    return f"{took:.2f}" if took >= 0.01 else "under 0.01"


def _stops_while_busy(sheet: Sheet, body: Checked, finding: _Finding) -> None:
    """stop() waits for nothing: asked again and again while another thread keeps the driver busy with status()
    and every sense, the usual stop() is still inside its time."""
    limit = sheet.limits.stop_ms
    begun, done = threading.Event(), threading.Event()
    failed: list[BaseException] = []

    def keep_busy() -> None:
        # One thread, one call after another, as the body program makes them: only stop() is promised safe
        # from any thread.
        begun.set()
        while not done.is_set():
            try:
                body.status()
                for sense in sheet.senses:
                    body.sense(sense.name)
            except Exception as e:  # noqa: BLE001
                failed.append(e)
                return

    busy = threading.Thread(target=keep_busy, name="bodycheck-busy", daemon=True)
    busy.start()
    begun.wait(RETURN_WITHIN_S)
    took: list[float] = []
    try:
        for _ in range(BUSY_STOPS):
            ms, raised = _stop_from_another_thread(body)
            if ms is None:
                finding.wrong.append(
                    f"with its senses being read from another thread, stop() had not returned after {RETURN_WITHIN_S:g} s"
                )
                raise _CannotGoOn("stop() does not return")
            if raised is not None:
                finding.wrong.append(f"with its senses being read from another thread, stop() failed: {_why(raised)}")
                return
            took.append(ms)
            time.sleep(BUSY_GAP_S)
    finally:
        done.set()
        busy.join(RETURN_WITHIN_S)
    if busy.is_alive():
        finding.wrong.append(f"a reading begun while stop() was being asked had not answered after {RETURN_WITHIN_S:g} s")
        raise _CannotGoOn("a sense does not answer")
    if failed:
        finding.wrong.append(f"a reading failed while stop() was being asked: {_why(failed[0])}")
    usual = statistics.median(took)
    if usual > limit:
        finding.wrong.append(
            f"with its senses being read from another thread, its usual stop() took {usual:.0f} ms, and its time is "
            f"{limit} ms: stop() waits for nothing, not even for a call that holds the body"
        )
    else:
        finding.notes.append(
            f"asked {len(took)} times while its senses were being read from another thread, its usual stop() took "
            f"{_ms(usual)} ms. That is evidence that stop() waits for no other call, and not proof: the check cannot "
            "hold a driver in the middle of a call, and only the driver's own tests can"
        )


def _not_played(sheet: Sheet, finding: _Finding) -> list[Action]:
    """The actions the check will play, with a note for each it will not."""
    for action in sheet.actions:
        if action.does.form == "generator":
            finding.notes.append(f"{action.name}: not played (nothing can run a generator yet)")
        elif action.klass not in PLAYED:
            finding.notes.append(f"{action.name}: not played (the check never runs an action that {action.klass})")
    actions = [a for a in sheet.actions if _playable(a)]
    if not actions:
        finding.notes.append("it comes with no actions the check can play")
    return actions


class _Seen:
    """A driver, seen from outside: every one of its calls that is made is written down, then passed on."""

    def __init__(self, driver: Any):
        self._driver = driver
        self.calls: list[str] = []

    def __getattr__(self, name: str) -> Any:
        theirs = getattr(self._driver, name)
        if name not in CALLS and name != "command":
            return theirs

        def passed_on(*args: Any, **kwargs: Any) -> Any:
            self.calls.append(name)
            return theirs(*args, **kwargs)

        return passed_on


def _falls(sheet: Sheet, driver: Any, body: Checked, player: _Player, finding: _Finding) -> None:
    """A fall, simulated, brings the reflex and nothing else."""
    finding.ran = True
    balance = sheet.sense_of("balance")
    limit = sheet.limits.tilt_deg
    if balance is None or limit is None:
        finding.applies = False
        finding.notes.append("it has no sense of balance" if balance is None else "its sheet names no tilt limit")
        return
    if player.here != sheet.settle:
        player.settle()
    seen = _Seen(driver)
    reflex = Fall(sheet, Checked(sheet, seen))  # everything the reflex does reaches the driver through `seen`

    def said(calls: list[str]) -> str:
        return ", ".join(f"{c}()" for c in calls) or "nothing"

    try:
        own = body.sense(balance.name)  # its own reading, asked for by the check and not by the reflex
        reflex.feel(own)
        tilt = tilt_of(own["roll_deg"], own["pitch_deg"])
        if seen.calls:
            finding.wrong.append(
                f"settled and left alone, it reads a tilt of {tilt:.0f} degrees and its limit is {limit:g}: "
                f"that brought {said(seen.calls)}"
            )
            return
        finding.notes.append(f"settled, it reads a tilt of {tilt:.0f} degrees; its limit is {limit:g}")

        fallen = {"roll_deg": 0.0, "pitch_deg": float(limit) + FALL_BY_DEG, "turn_dps": 0.0}
        reflex.feel(fallen)
        reflex.feel(fallen)  # still fallen: the reflex has nothing more to do
        at_fall = list(seen.calls)
        if at_fall != ["stop"]:
            finding.wrong.append(f"a fall brought {said(at_fall)}, where the reflex is stop() alone")
        reflex.feel({"roll_deg": 0.0, "pitch_deg": 0.0, "turn_dps": 0.0})
        level = seen.calls[len(at_fall) :]
        if level != ["settle"]:
            finding.wrong.append(f"level again brought {said(level)}, where the reflex is settle() alone")
    except Exception as e:  # noqa: BLE001
        finding.wrong.append(f"the reflex failed: {_why(e)}")
    finally:
        player.recover()


# ------------------------------------------------------------------------------------------ no network


def _address(host: Any) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """The host as a written-out address, or None when it is a name that would have to be looked up."""
    if isinstance(host, (bytes, bytearray)):
        host = host.decode("ascii", "replace")
    try:
        return ipaddress.ip_address(str(host).split("%")[0])
    except ValueError:
        return None


def _here(host: Any) -> bool:
    """Is this host this computer itself?"""
    if isinstance(host, (bytes, bytearray)):
        host = host.decode("ascii", "replace")
    if host is None or host == "" or str(host).lower() == "localhost":
        return True
    ip = _address(host)
    if ip is None:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    return ip.is_loopback or bool(mapped and mapped.is_loopback)


def _outward(family: Any, address: Any) -> str | None:
    """Where this would go, when that is beyond this computer. None when it is not the network's business."""
    if family not in (socket.AF_INET, socket.AF_INET6) or not isinstance(address, tuple) or not address:
        return None
    if _here(address[0]):
        return None
    return f"{address[0]}:{address[1]}" if len(address) > 1 else str(address[0])


class _NoNetwork:
    """While it is held, every outward connection in this process is refused and written down."""

    NAMES = ("connect", "connect_ex", "sendto")

    def __enter__(self) -> "_NoNetwork":
        self.tried: list[str] = []
        tried = self.tried
        theirs = {name: getattr(socket.socket, name) for name in self.NAMES}
        self._own = {name: vars(socket.socket)[name] for name in self.NAMES if name in vars(socket.socket)}
        self._lookup = lookup = socket.getaddrinfo

        def refuse(where: str) -> None:
            tried.append(where)
            raise OSError(errno.ENETUNREACH, f"the body check allows no network ({where})")

        def connect(sock: socket.socket, address: Any) -> Any:
            where = _outward(sock.family, address)
            if where:
                refuse(where)
            return theirs["connect"](sock, address)

        def connect_ex(sock: socket.socket, address: Any) -> Any:
            where = _outward(sock.family, address)
            if where:
                tried.append(where)
                return errno.ENETUNREACH
            return theirs["connect_ex"](sock, address)

        def sendto(sock: socket.socket, data: Any, *rest: Any) -> Any:
            where = _outward(sock.family, rest[-1]) if rest else None
            if where:
                refuse(where)
            return theirs["sendto"](sock, data, *rest)

        def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
            # A written-out address is not looked up anywhere: it is refused when it is connected to.
            if not _here(host) and _address(host) is None:
                tried.append(str(host))
                raise socket.gaierror(socket.EAI_NONAME, f"the body check allows no network ({host})")
            return lookup(host, *args, **kwargs)

        socket.socket.connect = connect  # type: ignore[method-assign]
        socket.socket.connect_ex = connect_ex  # type: ignore[method-assign]
        socket.socket.sendto = sendto  # type: ignore[method-assign]
        socket.getaddrinfo = getaddrinfo
        return self

    def __exit__(self, *exc: Any) -> None:
        for name in self.NAMES:
            if name in self._own:
                setattr(socket.socket, name, self._own[name])
            else:
                delattr(socket.socket, name)  # back to the one it inherits
        socket.getaddrinfo = self._lookup


def _without_network(found: dict[str, _Finding], tried: list[str]) -> None:
    """The body still passes with no network: the rest was run with every outward connection refused."""
    finding = found["network"]
    others = [found[key].outcome for key, _ in ITEMS if key != "network"]
    if not tried:
        if NOT_RUN not in others:  # cut short, the check has not seen enough of the body to say
            finding.ran = True
            finding.notes.append("nothing reached for the network")
        return
    finding.ran = True
    where = ", ".join(tried[:3]) + (", ..." if len(tried) > 3 else "")
    passed = all(outcome in (PASS, NONE) for outcome in others)
    line = f"{len(tried)} outward connection(s) were tried and refused ({where})"
    if passed:
        finding.notes.append(f"{line}, and it passed without them")
    else:
        finding.wrong.append(f"{line}, and it did not pass without them")


# ---------------------------------------------------------------------------------------------- by hand


def main(argv: list[str] | None = None, clock: Clock | None = None, options: Mapping[str, Any] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m tools.bodycheck",
        description="The body check: the one test a wrapper must pass. Run it dry, then live.",  # DRAFT
    )
    parser.add_argument("folder", help="the wrapper's folder: the one that holds its sheet")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry", action="store_true", help="the servos' power is off (this is what it does unless told)")
    mode.add_argument("--live", action="store_true", help="the servos have power: the body moves")
    parser.add_argument(
        "--option", action="append", default=[], metavar="KEY=VALUE", help="an option of this body's own driver"
    )
    args = parser.parse_args(argv)
    given = dict(options or {})
    for pair in args.option:
        key, equals, value = pair.partition("=")
        if not equals or not key:
            parser.error(f"an option is KEY=VALUE, and '{pair}' is not")
        given[key] = value

    how = LIVE if args.live else DRY
    if how == LIVE:  # DRAFT
        print("LIVE: it will move. Give it room, on the floor and not on a table. Ctrl-C stops it.", flush=True)
    else:  # DRAFT
        print("DRY: switch its servos' power off first. Nothing here can tell whether you have.", flush=True)
    try:
        report = check(args.folder, how, clock, given)
    except KeyboardInterrupt:
        print("Stopped by hand: it was halted and put away. The check did not finish.")  # DRAFT
        return 130
    print("\n".join(report.lines()))
    if report.passed and how == DRY:
        print("Now run it again with --live.")  # DRAFT
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
