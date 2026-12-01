"""Readings into events: what happens to a body, told by its senses (the design book, Part 12, "Its reflexes").

    events = Events(sheet, clock)
    for event in events.feel("balance", reading): ...

It knows senses by their kind, never a body by its name:

    PICKED_UP   balance: pushed up past LIFT_G, then lighter than CARRIED_G within a second, as a lift does
    PUT_DOWN    after PICKED_UP: pushed again past LIFT_G, then still at about 1 g for STILL_S
    PATTED      touch: a pad touched and let go before a hold is STOP, or a stroke along it
    NEAR        range: something comes nearer than NEAR_M where nothing was
    HEARD       sound bearing: a sound from somewhere, after quiet

PICKED_UP and PUT_DOWN need a balance reading that says how hard the body is pressed down (`up_g`, 1 at rest); a body
whose balance cannot tell never has them. The numbers are RoverByteOS's (its 18000 and 13000 counts at 16384 a g),
DRAFT until the bench: a balance sensor alone cannot tell a dog held still in the air from one set down.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from ..brainstem.stop import HOLD_S
from ..clock import Clock
from ..sheet import Sheet

LIFT_G = 1.10  # DRAFT: pushed up this hard, it is being lifted (or set down)
CARRIED_G = 0.80  # DRAFT: lighter than this soon after a lift, it is in the air
LIFT_WITHIN_S = 1.0  # DRAFT: the lightness must follow the push within this
STILL_G = 0.05  # DRAFT: this near 1 g, it is still
STILL_S = 0.5  # DRAFT: still this long after a push, it has been put down
NEAR_M = 0.30  # DRAFT: nearer than this, something has come near
NEAR_AGAIN_M = 0.40  # it must go further than this before it can come near again


@dataclass(frozen=True)
class Event:
    name: str
    at: float
    detail: Mapping[str, Any] = field(default_factory=dict)


class Events:
    def __init__(self, sheet: Sheet, clock: Clock | None = None):
        self._kind = {s.name: s.kind for s in sheet.senses}
        self._clock = clock or Clock()
        self._lift = "resting"  # resting, lifting, carried, landing
        self._lift_since = 0.0
        self._touched_since: float | None = None
        self._pad: str | None = None
        self._stroke: str | None = None
        self._near = False
        self._heard = False

    def feel(self, name: str, reading: Mapping[str, Any] | None) -> list[Event]:
        """One reading of one sense, as it is read. Returns what happened."""
        kind = self._kind.get(name)
        if not isinstance(reading, Mapping) or kind is None:
            return []
        now = self._clock.now()
        if kind == "balance":
            return self._balance(reading, now)
        if kind == "touch":
            return self._touch(reading, now)
        if kind == "range":
            return self._range(reading, now)
        if kind == "sound_bearing":
            return self._sound(reading, now)
        return []

    @property
    def carried(self) -> bool:
        """Off the ground, as far as it can tell."""
        return self._lift in ("carried", "landing")

    def _balance(self, reading: Mapping[str, Any], now: float) -> list[Event]:
        g = reading.get("up_g")
        if not _number(g):
            return []
        state = self._lift
        if state == "resting":
            if g >= LIFT_G:
                self._lift, self._lift_since = "lifting", now
        elif state == "lifting":
            if g <= CARRIED_G:
                self._lift = "carried"
                return [Event("PICKED_UP", now, {"up_g": g})]
            if now - self._lift_since > LIFT_WITHIN_S:
                self._lift = "resting"  # a bump, not a lift
        elif state == "carried":
            if g >= LIFT_G:
                self._lift, self._lift_since = "landing", now
        elif state == "landing":
            if abs(g - 1.0) > STILL_G:
                self._lift_since = now  # not still yet
            elif now - self._lift_since >= STILL_S:
                self._lift = "resting"
                return [Event("PUT_DOWN", now)]
        return []

    def _touch(self, reading: Mapping[str, Any], now: float) -> list[Event]:
        pad, stroke = reading.get("pad"), reading.get("stroke")
        out: list[Event] = []
        if stroke is not None and stroke != self._stroke:
            out.append(Event("PATTED", now, {"pad": pad, "stroke": stroke}))
        self._stroke = stroke
        if pad is not None and stroke is None:
            if self._touched_since is None:
                self._touched_since, self._pad = now, pad
        elif self._touched_since is not None:
            if stroke is None and now - self._touched_since < HOLD_S:  # held longer, it was STOP, not a pat
                out.append(Event("PATTED", now, {"pad": self._pad, "stroke": None}))
            self._touched_since = None
        return out

    def _range(self, reading: Mapping[str, Any], now: float) -> list[Event]:
        m = reading.get("m")
        if _number(m) and m < NEAR_M and not self._near:
            self._near = True
            return [Event("NEAR", now, {"m": m})]
        if m is None or (_number(m) and m > NEAR_AGAIN_M):
            self._near = False
        return []

    def _sound(self, reading: Mapping[str, Any], now: float) -> list[Event]:
        deg = reading.get("deg")
        if _number(deg) and not self._heard:
            self._heard = True
            return [Event("HEARD", now, {"deg": deg})]
        if deg is None:
            self._heard = False
        return []


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v
