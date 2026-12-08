"""The reflexes: what a body does by itself, with no model, when something happens to it (the design book, Part 12).

    PICKED_UP   ROAM turns itself off, every channel halts and what was queued is dropped; then its `picked_up`
    PUT_DOWN    its `put_down`
    PATTED      the lights warm (a glad manner); then its `patted`. While ASK FIRST has a question open a pat is its
                yes instead, and brings no action of its own
    FELL        the fall reflex has stopped it and settled it once level; then its `fell` (it rises)

Which actions answer each is the body's own, named in its sheet's `reflexes` (RoverByteOS wrote the first three and
never switched them on). Each action still goes through the gate, so a reflex is logged like any beat and is held to
every limit; only STOP goes round the gate. NEAR and HEARD bring no reflex: they may start a turn (B-17).
"""

from __future__ import annotations

import logging
from typing import Any

from ..basal_ganglia.keys import REFLEX
from ..senses.events import Event

log = logging.getLogger(__name__)

WARM = "GLAD"  # DRAFT: the manner the lights take when the body is patted


class Reflexes:
    def __init__(self, program: Any):
        """`program` is the body program: its sheet, its gate, its STOP (`reflex`), `do` and `mood`."""
        self._program = program
        self.done: list[tuple[str, tuple[Any, ...]]] = []  # each reflex, and the beats it started

    def on(self, event: Event) -> tuple[Any, ...]:
        """One event. Returns the beats its reflex started, if any."""
        p = self._program
        if event.name == "PICKED_UP":
            p.gate.lifted()
            p.reflex.stop()  # halt and drop, without settling: it is in the air
            return self._play("picked_up")
        if event.name == "PUT_DOWN":
            return self._play("put_down")
        if event.name == "PATTED":
            try:
                p.mood(WARM)
            except Exception:
                log.exception("the lights could not warm")
            if p.gate.asker.answer(True, "pat"):
                return ()
            return self._play("patted")
        return ()

    def risen(self) -> tuple[Any, ...]:
        """The body fell, was settled when level again, and now rises."""
        return self._play("fell")

    def _play(self, reflex: str) -> tuple[Any, ...]:
        names = self._program.sheet.reflexes.get(reflex, ())
        handles = tuple(self._program.do(name, {}, written=f"(reflex: {reflex})", by=REFLEX) for name in names)
        if handles:
            self.done.append((reflex, handles))
        return handles
