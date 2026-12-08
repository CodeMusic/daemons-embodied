"""The gate: the questions every DO beat is asked before the body moves (the design book, Part 5).

    1  KNOWN?          is it in the repertoire, with arguments that fit?
    2  FROM HERE?      is the body in a posture it starts from? if not, is there a way there?
    3  ALLOWED?        its class, against where the body is and the hour
    4  WITHIN LIMITS?  every pose it names inside every joint's range (the motion engine holds the rest)
    5  AGREED?         only of what a model proposes: do two independent minds both say yes? (`keys.py`, B-40)

Question 3 turns on the action's class:

    gesture                          go
    sound                            go by day; no-go in quiet hours
    travel                           go if ROAM is on and there is room; ask first if ROAM is on and no room can
                                     be seen; no-go if ROAM is off
    asks                             go
    untrusted (any not yet trusted)  ask first
    sends, spends, deletes, moves    ask first, always: HANDS' four (C-462)

**ROAM** is a person's switch: this body is on the floor and may walk. It is off when a body starts and turns
itself off when the body is lifted, and the body's own state never turns it on. **A low cell refuses travel**,
and **a body resting because it is too warm** moves only in place until it has cooled (both set by the brainstem).

**ASK FIRST** is said aloud and shown on the phone (`AskFirst`); a yes by voice, a tap or a pat lets it run, and ten
seconds of silence is a no.

**Every beat that reaches the gate is logged with its outcome**: gone, asked and allowed, asked and refused, or
dropped (`GateLog`, a file in the body's own state folder, or memory only).

STOP is not here: it goes round the gate (`embodied/brainstem/stop.py`).
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field, replace
from datetime import datetime, time as daytime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from ..clock import Clock
from ..sheet import Action, Refused, Sheet
from .keys import MODEL, PERSON, REFLEX, Proposal, TwoKeys
from .repertoire import Repertoire

GO, ASK, NO_GO, DROPPED = "go", "ask", "no-go", "dropped"
# What the log says happened to a beat.
GONE, ALLOWED, REFUSED = "gone", "asked and allowed", "asked and refused"

HANDS = ("sends", "spends", "deletes", "moves")  # reach outside the body: always asked about
IN_PLACE = ("gesture", "sound", "asks")  # what a body resting from the heat may still do
ASK_FOR_S = 10.0  # silence this long is a no

# The user's, 2026-12-07: the hours a sound is not made, and how much room ahead counts as room to walk.
QUIET_HOURS = (daytime(22, 0), daytime(7, 0))
ROOM_M = 0.30

# The words of each question (the user's, 2026-12-07), said aloud and shown on the phone. `{says}` is the action's own line.
QUESTIONS = {
    "untrusted": "May I try something new? I would {says}.",
    "travel": "I cannot see the way ahead. May I walk?",
    "sends": "May I send something? I would {says}.",
    "spends": "May I spend something? I would {says}.",
    "deletes": "May I delete something? I would {says}.",
    "moves": "May I move something? I would {says}.",
}


def room_from(reading: Mapping[str, Any] | None, need_m: float = ROOM_M) -> bool | None:
    """From a range reading: True when there is room ahead (nothing in range counts as room), False when something
    is close, None when there is no reading to tell by."""
    if not isinstance(reading, Mapping) or "m" not in reading:
        return None
    m = reading["m"]
    if m is None:
        return True  # nothing in range: the way is clear as far as it can see
    if isinstance(m, bool) or not isinstance(m, (int, float)):
        return None
    return m >= need_m


def quiet(at: daytime, hours: tuple[daytime, daytime] | None) -> bool:
    if hours is None:
        return False
    start, end = hours
    return start <= at < end if start <= end else (at >= start or at < end)


@dataclass(frozen=True)
class Verdict:
    """What the gate made of one beat. `way` is the actions that get the body to where this one starts."""

    name: str
    written: str
    outcome: str  # GO, ASK, NO_GO or DROPPED
    why: str
    question: str = ""  # its question, when the outcome is ASK
    action: Action | None = None
    args: Mapping[str, float | str] = field(default_factory=dict)
    way: tuple[Action, ...] = ()


@dataclass(frozen=True)
class Passage:
    """A beat after the gate: `runs` when it may go on to the motion engine. `outcome` is what was logged."""

    verdict: Verdict
    outcome: str  # GONE, ALLOWED, REFUSED or DROPPED

    @property
    def runs(self) -> bool:
        return self.outcome in (GONE, ALLOWED)


class GateLog:
    """Every beat that reaches the gate, with its outcome: one JSON line each, in the body's own state folder. With
    no file it is kept in memory only. Never holds more than the beat's name, as written, and why."""

    def __init__(self, path: str | Path | None = None, keep: int = 500):
        self.path = Path(path) if path is not None else None
        self.recent: list[dict[str, str]] = []
        self._keep = keep
        self._lock = threading.Lock()

    def write(self, verdict: Verdict, outcome: str, when: datetime | None = None) -> None:
        line = {
            "at": (when or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
            "name": verdict.name,
            "written": verdict.written[:80],
            "outcome": outcome,
            "why": verdict.why,
        }
        with self._lock:
            self.recent.append(line)
            del self.recent[: -self._keep]
            if self.path is not None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(line) + "\n")


class AskFirst:
    """ASK FIRST: the question is said aloud and shown on the phone, and the first answer from any of them wins.

    `tell` is every way the question is put: each is handed the question's words (the voice, the phone). An answer
    comes back by `answer(yes, by)` from any thread: by voice, a tap on the phone or a pat on the head. Silence for
    ten seconds is a no. One question at a time; a new one while one is open is a no."""

    def __init__(self, tell: Iterable[Callable[[str], None]] = (), clock: Clock | None = None, wait_s: float = ASK_FOR_S):
        self._tell = list(tell)
        self._clock = clock or Clock()
        self._wait_s = wait_s
        self._lock = threading.Lock()
        self._open = False
        self._answer: bool | None = None
        self.question: str | None = None  # the open question's words, for whoever shows it
        self.by: str | None = None  # who answered the last question, or None for silence

    def answer(self, yes: bool, by: str) -> bool:
        """An answer to the open question. Returns whether there was one open to answer."""
        with self._lock:
            if not self._open or self._answer is not None:
                return False
            self._answer = bool(yes)
            self.by = by
            return True

    def cancel(self) -> None:
        """STOP: an open question is answered no."""
        self.answer(False, "stop")

    def ask(self, question: str) -> bool:
        with self._lock:
            if self._open:
                return False
            self._open, self._answer, self.by, self.question = True, None, None, question
        try:
            for tell in self._tell:
                try:
                    tell(question)
                except Exception:  # a phone that is not there must not keep the voice from asking
                    pass
            deadline = self._clock.now() + self._wait_s
            while True:
                with self._lock:
                    if self._answer is not None:
                        return self._answer
                if self._clock.now() >= deadline:
                    return False
                self._clock.sleep(0.05)
        finally:
            with self._lock:
                self._open, self.question = False, None


class Gate:
    def __init__(
        self,
        sheet: Sheet,
        repertoire: Repertoire,
        asker: AskFirst | None = None,
        log: GateLog | None = None,
        quiet_hours: tuple[daytime, daytime] | None = QUIET_HOURS,
        wall: Callable[[], datetime] | None = None,
        keys: TwoKeys | None = None,
    ):
        """`wall` is the time of day, handed in so the hour can be tested; the body's own clock by default."""
        self.sheet = sheet
        self.repertoire = repertoire
        self.asker = asker or AskFirst()
        self.log = log or GateLog()
        self.keys = keys or TwoKeys()  # with no minds, nothing a model proposes is agreed to
        self.quiet_hours = quiet_hours
        self._wall = wall or (lambda: datetime.now().astimezone())
        self._roam = False  # off when a body starts
        self.low_cell = False  # the brainstem's: refuses travel
        self.resting = False  # the brainstem's: too warm, so only what stays in place

    # ----------------------------------------------------------------------------------------- ROAM

    @property
    def roam(self) -> bool:
        return self._roam

    def set_roam(self, on: bool) -> None:
        """A person's switch, from the app or by voice. Nothing a model writes reaches it."""
        self._roam = bool(on)

    def lifted(self) -> None:
        """The body was picked up: ROAM turns itself off."""
        self._roam = False

    # ------------------------------------------------------------------------------------ the questions

    def judge(
        self,
        name: str,
        args: Mapping[str, Any] | None = None,
        posture: str | None = None,
        room: bool | None = None,
        written: str = "",
    ) -> Verdict:
        """Ask the first four questions of one beat, and say nothing yet. `posture` is where the body is (its settle
        posture if not given), `room` what its range sense shows ahead (see `room_from`)."""
        written = written or (name if isinstance(name, str) else "")
        here = posture or self.sheet.settle

        # 1 KNOWN?
        action = self.repertoire.action(name) if isinstance(name, str) else None
        if action is None:
            return Verdict(str(name)[:32], written, DROPPED, "it is not in the repertoire")
        try:
            checked = action.arguments(args)
        except Refused as e:
            return Verdict(action.name, written, DROPPED, f"its arguments do not fit: {e}", action=action)

        # 2 FROM HERE?
        way: list[Action] | None = None
        for start in sorted(action.starts, key=lambda s: s != here):
            route = self.repertoire.way(here, start)
            if route is not None and (way is None or sum(a.ms for a in route) < sum(a.ms for a in way)):
                way = route
        if way is None:
            return Verdict(action.name, written, DROPPED, f"no way from '{here}' to where it starts", action=action)

        # 3 ALLOWED? The steps on the way are asked too; the strictest answer wins.
        outcome, why, question = GO, "", ""
        for step in [*way, action]:
            o, w, q = self._allowed(step, room)
            if _strictness(o) > _strictness(outcome):
                outcome, why, question = o, w, q
        if outcome == NO_GO:
            return Verdict(action.name, written, NO_GO, why, action=action, args=checked, way=tuple(way))

        # 4 WITHIN LIMITS? Every pose it names is inside every joint's range; the motion engine holds speed and rest.
        for step in [*way, action]:
            for k in step.does.keyframes:
                try:
                    self.sheet.check_move(k.pose, max(1, k.ms))
                except Refused as e:
                    return Verdict(action.name, written, DROPPED, f"{step.name} is outside its limits: {e}", action=action)

        return Verdict(action.name, written, outcome, why or "allowed", question, action, checked, tuple(way))

    def _allowed(self, action: Action, room: bool | None) -> tuple[str, str, str]:
        klass = action.klass
        says = action.says.rstrip(".")
        if klass in HANDS:
            return ASK, f"{klass} reaches outside the body", QUESTIONS[klass].format(says=says)
        if self.resting and klass not in IN_PLACE:
            return NO_GO, "it is resting: it is too warm to move", ""
        if klass == "sound" and quiet(self._wall().time(), self.quiet_hours):
            return NO_GO, "it is the quiet hours", ""
        if klass == "travel":
            if not self._roam:
                return NO_GO, "ROAM is off", ""
            if self.low_cell:
                return NO_GO, "its cell is low", ""
            if room is not True:
                return ASK, "no room ahead can be seen", QUESTIONS["travel"]
        if not self.repertoire.trusted(action.name):
            return ASK, "it is not trusted yet", QUESTIONS["untrusted"].format(says=says)
        return GO, "", ""

    # -------------------------------------------------------------------------------------- passing

    def passes(
        self,
        name: str,
        args: Mapping[str, Any] | None = None,
        posture: str | None = None,
        room: bool | None = None,
        written: str = "",
        by: str = MODEL,
        asked: str = "",
        again: Callable[[], tuple[str | None, bool | None]] | None = None,
        cancel: threading.Event | None = None,
    ) -> Passage:
        """Judge one beat, ask first if it must, and log what happened to it. Blocks while it asks.

        `by` is who proposes it, and it is a model's unless it is said to be a person's or a reflex's: a model's is
        asked the fifth question, with `asked`, what was said to it. Minds take time, so `again` is the posture and
        the room read afresh, and the first four are asked once more. `cancel` is STOP's."""
        verdict = self.judge(name, args, posture, room, written)
        if by not in (PERSON, REFLEX) and verdict.outcome in (GO, ASK):
            agreed, why = self.keys.agree(self._proposal(verdict, asked), cancel)
            if not agreed:
                verdict = replace(verdict, outcome=NO_GO, why=why, question="")
            elif again is not None:
                verdict = self.judge(name, args, *again(), written)
        if verdict.outcome == GO:
            outcome = GONE
        elif verdict.outcome == ASK:
            stopped = cancel is not None and cancel.is_set()  # then there is nothing left to ask about
            outcome = ALLOWED if not stopped and self.asker.ask(verdict.question) else REFUSED
        else:
            outcome = DROPPED  # no-go and unknown alike: it does not run, and the words around it are still said
        self.log.write(verdict, outcome)
        return Passage(verdict, outcome)

    def _proposal(self, verdict: Verdict, asked: str) -> Proposal:
        now = self._wall().time()
        hush = ", the quiet hours" if quiet(now, self.quiet_hours) else ""
        a = verdict.action
        return Proposal(a.name, a.says, a.klass, dict(verdict.args), asked, f"it is {now:%H:%M}{hush}")


def _strictness(outcome: str) -> int:
    return {GO: 0, ASK: 1, NO_GO: 2, DROPPED: 3}[outcome]
