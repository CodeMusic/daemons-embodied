"""The motion engine: an action, after the gate, into timed and limited movement (the design book, Part 5).

- **Every joint's range, speed and rest is held.** A pose is brought inside each joint's range; a move is never
  quicker than the joint's top speed allows; and a channel that has held a load longer than the sheet's `hold_s`
  rests for the overrun times its `rest_ratio` before its next action.
- **Only so many joints start to accelerate together** (`MOVERS`): the rest of a keyframe's joints start a moment
  later, a group at a time, so a small body's supply is not asked for every servo's surge at once.
- **Manner** (`manner.py`) scales the times by its tempo, and an in-place action's angles from where it started by
  its size. An action that changes posture keeps its angles: a sit must end sitting. **A maker's own routine is
  played at the driver's own speed**, with the arguments it was given (a walk's steps), so manner does not time it
  and neither does its record: the engine runs it and waits until the driver's `status().moving` no longer shows its
  channels. Its record's `knows.ms` is only a guess, used where a body cannot say what it is still doing.
- **Channels**: `Channels` says which are free; an action waits for every one it uses. Whether the next beat waits
  for it (HOLDS) or not (FLOWS) is the performance's to keep (B-11), from `Running.holds`.

`play` runs one action in the calling thread and returns when it is done; `stop()`, from any thread, ends every play
between one move and the next. The driver's own `stop()` is the brainstem's to call, not this engine's.
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol

from ..clock import Clock
from ..sheet import Action, Sheet
from .manner import EVEN, Feeling

MOVERS = 4  # DRAFT: joints that may start to accelerate together
STAGGER_MS = 40  # DRAFT: how much later the next group starts
STILL_DEG = 0.5  # a joint asked to move less than this is not moving
ROUTINE_START_S = 0.05  # a routine just run is taken to be under way at least this long, before `moving` is read
ROUTINE_LONGEST_S = 120.0  # a routine still moving after this is stopped as one that has gone wrong


class Moves(Protocol):
    """All the engine needs of the body program's hold on a driver."""

    def move(self, targets: Mapping[str, float], ms: int) -> None: ...
    def run(self, native: str, args: Mapping[str, float | str] | None = None) -> None: ...
    # and, where the body has it, status(): its `.moving` says which channels are still at something


@dataclass(frozen=True)
class Step:
    """One move: `targets` sent at `at_ms` from the action's start, to arrive `ms` later."""

    at_ms: int
    targets: Mapping[str, float]
    ms: int


@dataclass(frozen=True)
class Plan:
    action: Action
    steps: tuple[Step, ...] = ()
    native: str | None = None
    args: Mapping[str, float | str] = field(default_factory=dict)
    ms: int = 0
    pose: Mapping[str, float] = field(default_factory=dict)  # where each joint is left

    @property
    def holds(self) -> bool:
        return not self.action.flows


def plan(sheet: Sheet, action: Action, pose: Mapping[str, float], args: Mapping[str, Any] | None = None,
         feeling: Feeling = EVEN) -> Plan:
    """What an action will send, and when, from a pose, in a manner. Sends nothing."""
    tempo, size = feeling.tempo, feeling.size if action.ends is None else 1.0
    if action.does.form == "native":
        # the driver plays it at its own speed, with its own arguments: what it took before is only a guess
        return Plan(action, native=action.does.native, args=dict(args or {}), ms=action.knows.ms, pose=dict(pose))
    if action.does.form != "keyframes":
        return Plan(action, pose=dict(pose))  # it reads a sense, or plays a generator the engine does not have yet

    start = {j.id: float(pose.get(j.id, j.rest)) for j in sheet.joints}
    now = dict(start)
    steps: list[Step] = []
    t = 0
    for k in action.does.keyframes:
        targets: dict[str, float] = {}
        need_ms = 0.0
        for id, angle in k.pose.items():
            joint = sheet.joint(id)
            if joint is None:
                continue
            a = start[id] + (float(angle) - start[id]) * size
            a = max(joint.min, min(joint.max, a))
            targets[id] = a
            if joint.top_speed > 0:
                need_ms = max(need_ms, abs(a - now[id]) / joint.top_speed * 1000)
        ms = max(1, round(k.ms / tempo), math.ceil(need_ms))
        moving = sorted((id for id in targets if abs(targets[id] - now[id]) >= STILL_DEG),
                        key=lambda id: -abs(targets[id] - now[id]))
        still = {id: a for id, a in targets.items() if id not in moving}
        groups = [moving[i:i + MOVERS] for i in range(0, len(moving), MOVERS)] or [[]]
        for g, ids in enumerate(groups):
            part = {id: targets[id] for id in ids}
            if g == 0:
                part.update(still)
            if not part:
                continue
            offset = min(g * STAGGER_MS, ms - 1)
            steps.append(Step(t + offset, part, max(1, ms - offset)))
        now.update(targets)
        t += ms
    return Plan(action, tuple(steps), ms=t, pose=now)


class Channels:
    """Which channels are at something, and until when; and each one's rest after a long hold."""

    def __init__(self, sheet: Sheet):
        self._hold_ms = sheet.limits.hold_s * 1000 if sheet.limits.hold_s else None
        self._ratio = sheet.limits.rest_ratio or 0.0
        self._until: dict[str, float] = {}
        self._lock = threading.Lock()

    def free_at(self, channels: tuple[str, ...]) -> float:
        with self._lock:
            return max((self._until.get(c, 0.0) for c in channels), default=0.0)

    def take(self, channels: tuple[str, ...], start: float, ms: int) -> None:
        """Mark them busy from `start` for `ms`, and for their rest after it if the hold was long."""
        rest = 0.0
        if self._hold_ms is not None and ms > self._hold_ms:
            rest = (ms - self._hold_ms) * self._ratio
        with self._lock:
            for c in channels:
                self._until[c] = start + (ms + rest) / 1000

    def clear(self) -> None:
        """STOP: nothing is at anything now. A rest already owed is forgiven: the body is settling."""
        with self._lock:
            self._until.clear()


@dataclass(frozen=True)
class Running:
    plan: Plan
    started: float
    finished: bool  # False when STOP ended it

    @property
    def holds(self) -> bool:
        return self.plan.holds


class Engine:
    def __init__(self, sheet: Sheet, body: Moves, clock: Clock | None = None):
        self.sheet = sheet
        self._body = body
        self._clock = clock or Clock()
        self.channels = Channels(sheet)
        self.feeling: Feeling = EVEN
        settle = sheet.posture(sheet.settle)
        self.pose: dict[str, float] = {j.id: float(j.rest) for j in sheet.joints}
        if settle is not None:
            self.pose.update({k: float(v) for k, v in settle.pose.items()})
        self.posture = sheet.settle  # the posture the body is in, as far as the engine knows
        self.idled: dict[str, float] = {}  # where the idle layer has left a joint, when that is not its pose
        self.idle_lock = threading.Lock()  # an idle move and the start of an action, one at a time; never STOP's
        self._playing: list[tuple[str, ...]] = []
        self._generation = 0
        self._lock = threading.Lock()

    @property
    def playing(self) -> set[str]:
        """The channels an action is at just now."""
        with self._lock:
            return {c for uses in self._playing for c in uses}

    def stop(self) -> None:
        """End every play between one move and the next, and free every channel. Safe from any thread."""
        with self._lock:
            self._generation += 1
        self.channels.clear()

    def settled(self) -> None:
        """The body has gone to its settle posture (the brainstem settled it): the engine knows where it is."""
        self.posture = self.sheet.settle
        self.idled.clear()
        settle = self.sheet.posture(self.sheet.settle)
        if settle is not None:
            self.pose.update({k: float(v) for k, v in settle.pose.items()})

    def rest(self, channels: tuple[str, ...]) -> None:
        """Bring the joints of these channels back to the pose of the posture the body is in: an action cut short is
        settled where it stood, not left mid-move."""
        posture = self.sheet.posture(self.posture)
        if posture is None:
            return
        targets = {}
        for j in self.sheet.joints:
            if j.channel in channels and j.id in posture.pose:
                targets[j.id] = float(posture.pose[j.id])
        if not targets:
            return
        here = {**self.pose, **self.idled}
        ms = max(1, max(math.ceil(abs(a - here.get(id, a)) / self.sheet.joint(id).top_speed * 1000)
                        if self.sheet.joint(id).top_speed > 0 else 1 for id, a in targets.items()))
        self._body.move(targets, max(ms, 300))
        self._moved(targets)

    def play(self, action: Action, args: Mapping[str, Any] | None = None, feeling: Feeling | None = None,
             cancel: threading.Event | None = None) -> Running:
        """Run one action that has passed the gate, waiting first for its channels. `cancel` ends this play alone
        (an answer spoken over); `stop()` ends every play."""
        with self._lock:
            generation = (self._generation, cancel)
        p = plan(self.sheet, action, {**self.pose, **self.idled}, args, feeling or self.feeling)
        while self._clock.now() < self.channels.free_at(action.uses):
            if self._stopped(generation):
                return Running(p, self._clock.now(), False)
            self._clock.sleep(min(0.02, self.channels.free_at(action.uses) - self._clock.now()))
        with self.idle_lock:
            with self._lock:
                self._playing.append(action.uses)
        try:
            return self._perform(p, action, generation)
        finally:
            with self._lock:
                self._playing.remove(action.uses)

    def _moved(self, targets: Mapping[str, float]) -> None:
        self.pose.update(targets)
        for id in targets:
            self.idled.pop(id, None)

    def _perform(self, p: Plan, action: Action, generation: tuple[int, threading.Event | None]) -> Running:
        started = self._clock.now()
        self.channels.take(action.uses, started, p.ms)
        if p.native is not None:
            self._body.run(p.native, p.args)
            finished = self._wait_routine(started, p.ms, action.uses, generation)
            self.channels.take(action.uses, started, round((self._clock.now() - started) * 1000))  # what it took
        else:
            finished = True
            for step in p.steps:
                if not self._wait(started, step.at_ms, generation):
                    finished = False
                    break
                self._body.move(dict(step.targets), step.ms)
                self._moved(step.targets)
            if finished:
                finished = self._wait(started, p.ms, generation)
        if finished:
            self.posture = action.ends_in(self.posture)
            if p.native is not None:  # a routine of the maker's: where it leaves the joints is its posture's pose
                ends = self.sheet.posture(self.posture)
                if ends is not None:
                    self._moved({k: float(v) for k, v in ends.pose.items()
                                 if self.sheet.joint(k).channel in action.uses or k not in self.idled})
        return Running(p, started, finished)

    def _wait(self, started: float, at_ms: float, generation: tuple[int, threading.Event | None]) -> bool:
        until = started + at_ms / 1000
        while self._clock.now() < until:
            if self._stopped(generation):
                return False
            self._clock.sleep(min(0.02, until - self._clock.now()))
        return not self._stopped(generation)

    def _wait_routine(self, started: float, guess_ms: int, uses: tuple[str, ...],
                      generation: tuple[int, threading.Event | None]) -> bool:
        """A maker's routine is over when the driver no longer shows its channels moving; a body that cannot say is
        given its record's guess. One still moving after ROUTINE_LONGEST_S is cut short as gone wrong."""
        status = getattr(self._body, "status", None)
        if status is None:
            return self._wait(started, guess_ms, generation)
        if not self._wait(started, ROUTINE_START_S * 1000, generation):
            return False
        while True:
            if self._stopped(generation):
                return False
            try:
                busy = set(status().moving) & set(uses)
            except Exception:
                return self._wait(started, guess_ms, generation)
            if not busy:
                return True
            if self._clock.now() - started > ROUTINE_LONGEST_S:
                return False
            self._clock.sleep(0.02)

    def _stopped(self, generation: tuple[int, threading.Event | None]) -> bool:
        """`generation` is the engine's count of stops when the play began, and the play's own cancel."""
        count, cancel = generation
        if cancel is not None and cancel.is_set():
            return True
        with self._lock:
            return self._generation != count
