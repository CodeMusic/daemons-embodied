"""The fall reflex: tilt past the sheet's limit halts every channel; level again, the body settles.

It is one of STOP's five sources (Part 5), and like all of them it passes through no gate and no model: it is fed
balance readings and calls `stop()` and `settle()`, and nothing else, on the body program's hold on the driver.

    fall = Fall(sheet, body)          # body: embodied.driver.Checked
    fall.feel(body.sense("balance"))  # each reading, as it is read

A body with no sense of balance, or whose sheet names no tilt limit, has no such reflex: `applies` is False and
`feel` does nothing.

Fed from one thread. Readings become events (FELL and the rest) when the senses are built; until then this takes
the reading itself.
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Protocol

from ..sheet import Sheet

# Level again is a little inside the limit, so a body resting at the limit is not stopped and settled in turns.
EASE_DEG = 5.0


class Halts(Protocol):
    """All the reflex needs of a body."""

    def stop(self) -> None: ...
    def settle(self) -> None: ...


def tilt_of(roll_deg: float, pitch_deg: float) -> float:
    """How far the body's up is from the world's up, in degrees."""
    c = math.cos(math.radians(roll_deg)) * math.cos(math.radians(pitch_deg))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class Fall:
    def __init__(self, sheet: Sheet, body: Halts):
        self._body = body
        self._limit = sheet.limits.tilt_deg
        self.applies = self._limit is not None and sheet.sense_of("balance") is not None
        self.fallen = False

    def feel(self, reading: Mapping[str, Any]) -> bool:
        """Take one balance reading. Returns whether the body is fallen now.

        Past the limit: `stop()`, once. Level again: `settle()`, once. A reading that is not numbers changes
        nothing."""
        if not self.applies or not isinstance(reading, Mapping):
            return self.fallen
        roll, pitch = reading.get("roll_deg"), reading.get("pitch_deg")
        if not _number(roll) or not _number(pitch):
            return self.fallen
        tilt = tilt_of(roll, pitch)
        if not self.fallen and tilt > self._limit:
            self._body.stop()  # first: if it fails, the next reading asks again
            self.fallen = True
        elif self.fallen and tilt <= max(0.0, self._limit - EASE_DEG):
            self._body.settle()
            self.fallen = False
        return self.fallen
