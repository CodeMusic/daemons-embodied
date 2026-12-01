"""The body's senses read again and again, and handed to everything that acts on them by itself.

    senses = Senses(program)        # program: the body program, embodied/program.py
    senses.start()                  # a thread of its own
    senses.poll()                   # or one pass, for a test

Each pass reads, through the body program's hold on the driver:

    balance  every pass    the fall reflex (STOP when it tilts past its limit, settled and risen when level)
    touch    every pass    a hand held on it is STOP; a pat is an event
    range, sound bearing   every RANGE_S
    status   every STATUS_S   the cell and the heat (Watch: low, nearly empty, too warm)

and every reading becomes events (embodied/senses/events.py), each handed to the reflexes. A sense that fails to read
is let be until the next pass; nothing here waits on a model or on the network.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable

from ..brainstem.reflexes import Reflexes
from ..brainstem.stop import Held
from ..clock import Clock
from .events import Event, Events

log = logging.getLogger(__name__)

PASS_S = 0.05  # balance and touch: twenty times a second, as the PiDog's balance sensor reads
RANGE_S = 0.2
STATUS_S = 1.0
EVERY_PASS = ("balance", "touch")


class Senses:
    def __init__(self, program: Any, clock: Clock | None = None, heard: Callable[[Event], None] | None = None):
        """`heard` is handed the events that bring no reflex (NEAR, HEARD), for whatever may start a turn."""
        self._program = program
        self._clock = clock or program.clock
        self.events = Events(program.sheet, self._clock)
        self.reflexes = Reflexes(program)
        self.held = Held(program.reflex, self._clock)
        self._heard = heard
        self._senses = [(s.name, s.kind) for s in program.sheet.senses]
        self._last_range = self._last_status = None
        self._fallen = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def poll(self) -> list[Event]:
        """One pass over the senses. Returns the events it found."""
        now = self._clock.now()
        found: list[Event] = []
        slow = self._last_range is None or now - self._last_range >= RANGE_S
        if slow:
            self._last_range = now
        for name, kind in self._senses:
            if kind not in EVERY_PASS and not (slow and kind in ("range", "sound_bearing")):
                continue
            try:
                reading = self._program.body.sense(name)
            except Exception:
                continue  # read again next pass
            if kind == "balance":
                self._balance(reading)
            elif kind == "touch":
                self.held.feel(reading)
            for event in self.events.feel(name, reading):
                found.append(event)
                started = self.reflexes.on(event)
                if not started and self._heard is not None and event.name in ("NEAR", "HEARD"):
                    self._heard(event)
        if self._last_status is None or now - self._last_status >= STATUS_S:
            self._last_status = now
            try:
                self._program.watch.feel(self._program.body.status())
            except Exception:
                log.exception("the cell and the heat could not be read")
        return found

    def _balance(self, reading: Any) -> None:
        fall = self._program.fall
        if self.events.carried:
            return  # in a hand, a tilt is not a fall
        fallen = fall.feel(reading)
        if self._fallen and not fallen:
            self.reflexes.risen()  # the fall reflex settled it, level again: now it rises
        self._fallen = fallen

    # ------------------------------------------------------------------------------------------ its thread

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="body-feel", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(1.0)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(PASS_S):
            try:
                self.poll()
            except Exception:
                log.exception("a pass over the senses failed; the next one goes on")
