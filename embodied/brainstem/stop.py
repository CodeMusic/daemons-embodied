"""STOP: the reflex that goes round the gate and round every model (the design book, Part 5 and Part 11).

It has five sources, and all of them end in the same place:

    a word      "stop", heard on the body by a small model that listens for nothing else   pull("word")
    a touch     a hand held on it                                                          Held
    the phone   the red button on the body's page                                          pull("phone")
    a fall      tilt past the sheet's limit                                                Fall, through as_source("fall")
    cell, heat  too low, or too warm                                                       Watch

On any of them every channel halts (the driver's `stop()`, first and before anything else), whatever was queued is
dropped and speech is cut (the hooks the performance hands in), an open ASK FIRST is answered no, and the body goes
to its `settle` posture. Then it says what happened, once, if it can.

Nothing here waits on a model, a lock another call holds, or the network. A hook that fails does not keep the body
from settling.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Iterable, Mapping, Protocol

from ..clock import Clock
from ..sheet import Sheet

log = logging.getLogger(__name__)

SOURCES = ("word", "touch", "phone", "fall", "cell", "heat")

# DRAFT: what the body says once it has stopped, by source. None says nothing (a fall settles only when level).
SAID = {
    "word": "Stopped.",
    "touch": "Stopped.",
    "phone": "Stopped.",
    "fall": None,
    "cell": "My cell is low. I am lying down.",
    "heat": "I am too warm. I am resting.",
}

HOLD_S = 1.5  # a hand held this long on any pad is STOP; shorter is a pat
LOW_PERCENT, EMPTY_PERCENT = 20.0, 5.0  # DRAFT, for a body whose sheet gives no cell voltages
CHARGED_V = 0.2  # back above low by this much, the cell is no longer low
COOLED_C = 5.0  # back below warm by this much, the body has cooled


class Halts(Protocol):
    def stop(self) -> None: ...
    def settle(self) -> None: ...


class Reflex:
    def __init__(
        self,
        body: Halts,
        hooks: Iterable[Callable[[], None]] = (),
        tell: Callable[[str], None] | None = None,
        asker: Any = None,
        clock: Clock | None = None,
    ):
        """`body` is the body program's hold on its driver. `hooks` drop the queue and cut speech; `tell` says a
        line aloud; `asker` is the gate's ASK FIRST, whose open question STOP answers no."""
        self._body = body
        self._hooks = list(hooks)
        self._tell = tell
        self._asker = asker
        self._clock = clock or Clock()
        self._lock = threading.Lock()  # only for the record below: never held round the driver
        self.pulls: list[tuple[float, str]] = []  # when, and by what

    def hook(self, fn: Callable[[], None]) -> None:
        """Another thing to drop or cut on STOP (a performance, the voice). It goes first: what hands out beats is
        ended before the beats it has handed out are dropped."""
        self._hooks.insert(0, fn)

    def stop(self) -> None:
        """Halt every channel, drop what is queued, cut speech, refuse what was being asked. Does not settle."""
        self._body.stop()  # first: whatever fails after, the servos have been told
        for fn in self._hooks:
            try:
                fn()
            except Exception:
                log.exception("a STOP hook failed; the body carries on settling")
        if self._asker is not None:
            try:
                self._asker.cancel()
            except Exception:
                log.exception("ASK FIRST could not be cancelled")

    def settle(self) -> None:
        self._body.settle()

    def pull(self, source: str, settle: bool = True) -> None:
        """STOP, from one of its five sources."""
        if source not in SOURCES:
            raise ValueError(f"STOP has no source '{source}'")
        self.stop()
        with self._lock:
            self.pulls.append((self._clock.now(), source))
        if settle:
            self.settle()
        said = SAID.get(source)
        if said and self._tell is not None:
            try:
                self._tell(said)
            except Exception:
                log.exception("the body could not say why it stopped")

    def as_source(self, source: str) -> Halts:
        """A body for a reflex of its own (the fall's): its stop is STOP from that source, without settling, and
        its settle is the body's."""
        if source not in SOURCES:
            raise ValueError(f"STOP has no source '{source}'")
        reflex = self

        class _Source:
            def stop(self) -> None:
                reflex.pull(source, settle=False)

            def settle(self) -> None:
                reflex.settle()

        return _Source()


class Held:
    """A hand held on the body is STOP; a shorter touch is a pat, and is not. Fed touch readings as they are read."""

    def __init__(self, reflex: Reflex, clock: Clock | None = None, hold_s: float = HOLD_S):
        self._reflex = reflex
        self._clock = clock or Clock()
        self._hold_s = hold_s
        self._since: float | None = None
        self._fired = False

    def feel(self, reading: Mapping[str, Any] | None) -> bool:
        """One touch reading. Returns whether this reading was STOP."""
        touched = isinstance(reading, Mapping) and reading.get("pad") is not None and not reading.get("stroke")
        now = self._clock.now()
        if not touched:
            self._since, self._fired = None, False
            return False
        if self._since is None:
            self._since = now
        if not self._fired and now - self._since >= self._hold_s:
            self._fired = True
            self._reflex.pull("touch")
            return True
        return False


class Watch:
    """The cell and the heat, from each `status()`.

    Its cell low: STOP, it lies down and says so, and the gate refuses travel until the cell is charged again.
    Nearly empty: it settles and shuts itself down cleanly (`shut_down`). Too warm: STOP, and the gate lets it do
    only what stays in place until it has cooled."""

    def __init__(self, sheet: Sheet, reflex: Reflex, gate: Any = None, shut_down: Callable[[], None] | None = None):
        self._reflex = reflex
        self._gate = gate
        self._shut_down = shut_down
        cell = sheet.sense_of("cell")
        heat = sheet.sense_of("heat")
        self._low_v = cell.params.get("low_v") if cell else None
        self._empty_v = cell.params.get("empty_v") if cell else None
        self._warm_c = heat.params.get("warm_c") if heat else None
        self.low = False
        self.warm = False
        self.empty = False

    def feel(self, status: Any) -> None:
        self._cell(getattr(status, "cell_v", None), getattr(status, "cell_percent", None))
        self._heat(getattr(status, "heat_c", None))

    def _cell(self, v: Any, percent: Any) -> None:
        if self.empty:
            return
        if _number(v) and self._low_v is not None:
            empty = self._empty_v is not None and v <= self._empty_v
            low, charged = v <= self._low_v, v >= self._low_v + CHARGED_V
        elif _number(percent):
            empty = percent <= EMPTY_PERCENT
            low, charged = percent <= LOW_PERCENT, percent >= LOW_PERCENT + 5
        else:
            return
        if empty:
            self.empty = True
            self._set_low(True)
            self._reflex.pull("cell")
            if self._shut_down is not None:
                self._shut_down()
        elif low and not self.low:
            self._set_low(True)
            self._reflex.pull("cell")
        elif self.low and charged:
            self._set_low(False)

    def _set_low(self, low: bool) -> None:
        self.low = low
        if self._gate is not None:
            self._gate.low_cell = low

    def _heat(self, c: Any) -> None:
        if not _number(c) or self._warm_c is None:
            return
        if not self.warm and c >= self._warm_c:
            self._set_warm(True)
            self._reflex.pull("heat")
        elif self.warm and c <= self._warm_c - COOLED_C:
            self._set_warm(False)

    def _set_warm(self, warm: bool) -> None:
        self.warm = warm
        if self._gate is not None:
            self._gate.resting = warm


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v
