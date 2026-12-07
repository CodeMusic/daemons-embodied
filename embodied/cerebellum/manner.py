"""Manner: a daemon's feeling as tempo, size and the colour of its lights (the design book, Part 5).

The companion computes how a daemon feels; two numbers carry it to the body, **valence** (glad or not) and **arousal**
(stirred or still), each from -1 to 1. A calm, glad daemon wags slowly and wide; an excited one, quick and small. The
motion engine scales an action's times and angles by them, inside its limits, so the same action is never quite the
same twice and nothing has to be learned for that.

A manner can also be written as a beat, `{CURIOUS}`, and lasts until the next one (`mood`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..driver import Manner as Lights

# The moods a beat may name (the user's, 2026-12-07), as valence and arousal.
MOODS: dict[str, tuple[float, float]] = {
    "CALM": (0.4, -0.6),
    "GLAD": (0.7, 0.2),
    "EXCITED": (0.6, 0.9),
    "PLAYFUL": (0.6, 0.6),
    "CURIOUS": (0.3, 0.5),
    "SHY": (0.1, -0.3),
    "TIRED": (0.0, -0.8),
    "SAD": (-0.6, -0.5),
    "WARY": (-0.3, 0.4),
    "CROSS": (-0.7, 0.7),
}

# DRAFT: the colours at the ends of valence, and in the middle.
GLAD_RGB, NEUTRAL_RGB, LOW_RGB = (255, 180, 60), (235, 235, 255), (70, 110, 255)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


@dataclass(frozen=True)
class Feeling:
    valence: float = 0.0
    arousal: float = 0.0

    def __post_init__(self) -> None:
        for v in (self.valence, self.arousal):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
                raise ValueError("a feeling is two numbers, -1 to 1")
        object.__setattr__(self, "valence", _clamp(float(self.valence), -1.0, 1.0))
        object.__setattr__(self, "arousal", _clamp(float(self.arousal), -1.0, 1.0))

    @property
    def tempo(self) -> float:
        """How fast, 0.5 to 1.5: an action's times are divided by it."""
        return 1.0 + 0.5 * self.arousal

    @property
    def size(self) -> float:
        """How wide, 0.5 to 1.3: an in-place action's angles from where it started are multiplied by it."""
        return _clamp(1.0 + 0.2 * self.valence - 0.3 * self.arousal, 0.5, 1.3)

    @property
    def lights(self) -> Lights:
        """Its colour by valence, its brightness and rhythm by arousal."""
        v = self.valence
        far = GLAD_RGB if v >= 0 else LOW_RGB
        mix = [n + (f - n) * abs(v) for n, f in zip(NEUTRAL_RGB, far)]
        bright = 0.55 + 0.45 * (self.arousal + 1) / 2
        colour = tuple(int(round(_clamp(c * bright, 0, 255))) for c in mix)
        rhythm = "pulse" if self.arousal > 0.5 else "breathe" if self.arousal < -0.5 else "steady"
        return Lights(colour=colour, rhythm=rhythm, tempo=round(self.tempo, 2))


EVEN = Feeling()


def mood(name: str) -> Feeling | None:
    """A mood beat's name, in any spelling, as a feeling; None for one it does not know."""
    if not isinstance(name, str):
        return None
    key = "_".join(w for w in re.split(r"[\s\-_]+", name.strip()) if w).upper()
    found = MOODS.get(key)
    return Feeling(*found) if found else None
