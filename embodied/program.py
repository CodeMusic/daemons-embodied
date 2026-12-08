"""The body program: the one thing that holds the hardware, with the daemon's turn as its client (the design book,
Part 3). This is its inside; its own door (B-10) is to come and will call these same things.

    body = BodyProgram(sheet, Checked(sheet, driver), repertoire)
    handle = body.do("WAG", {}, written="{wag}")   # the gate, then the motion engine, on a thread of its own
    done = handle.wait()                          # ran or not, and what an action that asks read

Every DO goes through the gate; what passes is played by the motion engine; an action that asks reads its sense and
hands the reading back. STOP is the reflex's: it drops every action waiting, ends every one playing and settles the
body, whatever the turn is doing. An answer spoken over (`interrupt`) lets an action marked `finish` complete, brings
any other to rest where it stood, and drops the ones waiting.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any, Mapping

from .basal_ganglia.gate import AskFirst, Gate, GateLog, Passage, room_from
from .basal_ganglia.keys import MODEL, PERSON, REFLEX
from .basal_ganglia.repertoire import Repertoire
from .brainstem.fall import Fall
from .brainstem.stop import Reflex, Watch
from .cerebellum.idle import Idle
from .cerebellum.manner import EVEN, Feeling, mood
from .cerebellum.motion import Engine
from .clock import Clock
from .driver import Checked
from .sheet import Sheet

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Done:
    """What became of one DO beat."""

    name: str
    ran: bool  # it played to its end
    outcome: str  # the gate's: gone, asked and allowed, asked and refused, dropped; or "stopped", "cut"
    reading: Any = None  # what an action that asks read


class Handle:
    """One DO beat on its way. `holds`: the next beat waits for it; `asks`: its reading goes back to the model."""

    def __init__(self, name: str, holds: bool, asks: bool, finish: bool):
        self.name, self.holds, self.asks, self.finish = name, holds, asks, finish
        self.cancel = threading.Event()
        self.stopped = False  # set by STOP: nothing more is sent for it, not even a rest
        self._done = threading.Event()
        self._result: Done | None = None

    def _end(self, done: Done) -> None:
        self._result = done
        self._done.set()

    def wait(self, timeout: float | None = None) -> Done | None:
        """Its result, once it has ended; None if it has not within `timeout` seconds."""
        if not self._done.wait(timeout):
            return None
        return self._result

    @property
    def ended(self) -> bool:
        return self._done.is_set()


class BodyProgram:
    def __init__(
        self,
        sheet: Sheet,
        body: Checked,
        repertoire: Repertoire,
        asker: AskFirst | None = None,
        log_path: str | None = None,
        clock: Clock | None = None,
        tell: Any = None,
        **gate_options: Any,
    ):
        self.sheet = sheet
        self.body = body
        self.repertoire = repertoire
        self.clock = clock or Clock()
        self.gate = Gate(sheet, repertoire, asker or AskFirst(clock=self.clock), GateLog(log_path), **gate_options)
        self.engine = Engine(sheet, body, self.clock)
        self.idle = Idle(sheet)
        self.still = False  # after STOP, until an action runs: no idle movement
        self.reflex = Reflex(self, hooks=[self._drop_all], tell=tell, asker=self.gate.asker, clock=self.clock)
        self.fall = Fall(sheet, self.reflex.as_source("fall"))
        self.watch = Watch(sheet, self.reflex, self.gate)
        self.feeling: Feeling = EVEN
        self._handles: list[Handle] = []
        self._lock = threading.Lock()
        self._turn = threading.Condition()  # DO beats reach the gate one at a time, in the order they came
        # Two lines to the gate: what a model proposes waits for two minds, and nothing a person asks for and no
        # reflex ever waits behind it. In each, the number of the next beat handed out, and of the one to be taken.
        self._next = {True: 0, False: 0}
        self._serving = {True: 0, False: 0}

    # ---------------------------------------------------------------- what the reflex holds (Halts)

    def stop(self) -> None:
        self.still = True
        self.body.stop()  # the driver first, then everything that would move it again

    def settle(self) -> None:
        self.body.settle()
        self.engine.settled()

    def _drop_all(self) -> None:
        self.engine.stop()
        with self._lock:
            handles, self._handles = self._handles, []
        for h in handles:
            h.stopped = True
            h.cancel.set()

    # ---------------------------------------------------------------------------------- the turn's

    def do(self, name: str, args: Mapping[str, Any] | None = None, written: str = "", by: str = MODEL,
           asked: str = "") -> Handle:
        """One DO beat: through the gate and, if it passes, to the motion engine, on a thread of its own. `by` is who
        proposes it (a model, unless it is said to be a person or a reflex) and `asked` what was said to it."""
        model = by not in (PERSON, REFLEX)
        action = self.repertoire.action(name) if isinstance(name, str) else None
        handle = Handle(
            action.name if action else str(name)[:32],
            holds=bool(action and not action.flows),
            asks=bool(action and action.does.form == "reads"),
            finish=bool(action and action.finish),
        )
        with self._lock:
            self._handles.append(handle)
        with self._turn:
            number = self._next[model]
            self._next[model] += 1
        threading.Thread(target=self._run, args=(handle, number, model, name, args, written, by, asked), daemon=True).start()
        return handle

    def mood(self, word: str) -> None:
        """A manner beat: it lasts until the next one."""
        feeling = mood(word)
        if feeling is None:
            return
        self.feeling = self.engine.feeling = feeling
        if self.sheet.lights is not None:
            try:
                self.body.light(feeling.lights)
            except Exception:
                log.exception("the lights could not show the manner")

    @property
    def doing(self) -> list[str]:
        """The actions on their way just now, oldest first."""
        with self._lock:
            return [h.name for h in self._handles]

    def interrupt(self) -> None:
        """Spoken over, and it is speech: an action marked `finish` completes, any other is brought to rest where
        it stood, and the ones still waiting are dropped."""
        with self._lock:
            handles = list(self._handles)
        for h in handles:
            if not h.finish:
                h.cancel.set()

    def listening(self, on: bool) -> None:
        """The idle layer freezes while the body listens: servos are loud and the microphone is near."""
        self.idle.listening = bool(on)

    def speaking(self, on: bool) -> None:
        self.idle.speaking = bool(on)

    def room(self) -> bool | None:
        """What the range sense shows ahead, if the body has one."""
        sense = self.sheet.sense_of("range")
        if sense is None:
            return None
        try:
            return room_from(self.body.sense(sense.name))
        except Exception:
            return None

    # -------------------------------------------------------------------------------------- inside

    def _run(self, handle: Handle, number: int, model: bool, name: str, args: Mapping[str, Any] | None, written: str,
             by: str, asked: str) -> None:
        try:
            with self._turn:
                self._turn.wait_for(lambda: self._serving[model] == number)
            try:
                if handle.cancel.is_set():
                    handle._end(Done(handle.name, False, "stopped" if handle.stopped else "cut"))
                    return
                passage: Passage = self.gate.passes(
                    name, args, self.engine.posture, self.room(), written, by=by, asked=asked,
                    again=lambda: (self.engine.posture, self.room()), cancel=handle.cancel,
                )
            finally:
                with self._turn:
                    self._serving[model] += 1
                    self._turn.notify_all()
            if not passage.runs or handle.cancel.is_set():
                handle._end(Done(handle.name, False, passage.outcome if not passage.runs else "cut"))
                return
            v = passage.verdict
            self.still = False
            for step in v.way:
                r = self.engine.play(step, {}, self.feeling, handle.cancel)
                if not r.finished:
                    self._cut(handle, step.uses)
                    return
            if v.action.does.form == "reads":
                reading = self.body.sense(v.action.does.reads)
                handle._end(Done(handle.name, True, passage.outcome, reading))
                return
            r = self.engine.play(v.action, v.args, self.feeling, handle.cancel)
            if not r.finished:
                self._cut(handle, v.action.uses)
                return
            handle._end(Done(handle.name, True, passage.outcome))
        except Exception as e:  # a beat that fails is one that did not run; the body program carries on
            log.exception("a DO beat failed")
            handle._end(Done(handle.name, False, f"failed: {type(e).__name__}"))
        finally:
            with self._lock:
                if handle in self._handles:
                    self._handles.remove(handle)

    def _cut(self, handle: Handle, channels: tuple[str, ...]) -> None:
        stopped = handle.stopped or not handle.cancel.is_set()  # STOP's, not its own cancel
        if not stopped:
            try:
                self.engine.rest(channels)
            except Exception:
                log.exception("an action cut short could not be brought to rest")
        handle._end(Done(handle.name, False, "stopped" if stopped else "cut"))
