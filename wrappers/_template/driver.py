"""The driver for your body: the calls that reach its servos, senses, speaker and lights.

You have copied this folder. Write each call below for the parts your body has, and take out the calls for parts
it has not: the body check names any call the sheet needs and this file lacks. docs/adding-a-body.md is the whole
of it, and embodied/driver.py says what each call is given and what it answers.

Three rules bind every driver.

1. Nothing a model wrote ever reaches it. It is handed names and numbers already checked against the sheet. It
   never hands a name on to anything that would run it: a routine is looked up by its key in ROUTINES, a closed
   table of your own, and found nowhere else.
2. It refuses a target outside the sheet's range ITSELF, from its own table (`_refuse_outside_range`, already
   written below). The body program has checked already; the two checks are kept in two places on purpose, so
   do not call the body program's check and do not share code with it.
3. stop() is written first and proved first. It waits for nothing: not for a lock another call holds, not for a
   move to finish, not for a reply from the hardware that may never come. If your other calls share a lock,
   stop() needs a way round it.

Bring your maker's library in inside connect(), never at the top of this file, so that the sheet reads and the
tests run on a computer that does not have it.

`move`, `run`, `settle`, `play` and `light` return at once. What is still under way is told by status().moving.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from embodied.driver import BaseDriver, Manner, Sound, Status
from embodied.sheet import Refused, Sheet

# The maker's own routines this body may run, by key: the only names run() will take. An action reaches one
# with `does: {native: <key>}`.
ROUTINES: dict[str, Any] = {
    # "wave": ...,
}


class Driver(BaseDriver):
    hardware = True  # False only for a body that is nothing but its sheet
    natives = frozenset(ROUTINES)

    def __init__(self, sheet: Sheet, port: str = ""):
        # What follows `sheet` are this body's own options: where its hardware is, and the like. They come
        # from the body's own configuration, which is never kept in the repository.
        super().__init__(sheet)
        self._port = port
        self._range = {j.id: (float(j.min), float(j.max)) for j in sheet.joints}  # rule 2: its own table
        self._sent = {j.id: float(j.rest) for j in sheet.joints}  # where each joint was last sent

    # ------------------------------------------------------------------------------ every body has these

    def connect(self) -> None:
        """Open the hardware. Bring the maker's library in here."""
        raise NotImplementedError("connect() is not written yet")

    def close(self) -> None:
        """Leave it settled, then let the hardware go."""
        raise NotImplementedError("close() is not written yet")

    def status(self) -> Status:
        """Its cell, its heat, whether it is upright, whether each part answers, which channels are still
        moving, and where each joint was last sent (or is felt to be). Leave out what it cannot know."""
        raise NotImplementedError("status() is not written yet")

    def stop(self) -> None:
        """WRITE THIS FIRST. Halt every channel now and cut its sound. Safe from any thread at any moment,
        connected or not, and back within the sheet's time (150 ms unless the sheet says)."""
        raise NotImplementedError("stop() is not written yet, and it is the first to write")

    def settle(self) -> None:
        """Go to the posture the sheet names in `settle`, gently, and rest there."""
        raise NotImplementedError("settle() is not written yet")

    # ----------------------------------------------------------------------------------- a body with joints

    def move(self, targets: Mapping[str, float], ms: int) -> None:
        """Send joints toward angles, to arrive in `ms`. Return at once."""
        self._refuse_outside_range(targets)  # rule 2, before anything is sent
        if isinstance(ms, bool) or not isinstance(ms, int) or ms < 1:
            raise Refused("a move's time is a whole number of milliseconds")
        raise NotImplementedError("move() is not written yet")

    # ---------------------------------------------------------------- a body with routines of its maker's

    def run(self, native: str, args: Mapping[str, float | str]) -> None:
        """Run one of ROUTINES by its key. Return at once."""
        routine = ROUTINES.get(native) if isinstance(native, str) else None  # rule 1: looked up, never run by name
        if routine is None:
            raise Refused(f"'{native}' is not one of its routines")
        raise NotImplementedError("run() is not written yet")

    # ----------------------------------------------------------------------------------- each sense it has

    def sense(self, name: str) -> Mapping[str, Any]:
        """Read one sense, in its kind's units. The sheet's comments list each kind's fields."""
        sense = self.sheet.sense(name) if isinstance(name, str) else None
        if sense is None:
            raise Refused(f"it has no sense '{name}'")
        raise NotImplementedError(f"sense() is not written yet for a {sense.kind}")

    # ------------------------------------------------------------------------------------ a body with a voice

    def play(self, sound: Sound) -> None:
        """Play 16-bit samples on its speaker. Return at once."""
        raise NotImplementedError("play() is not written yet")

    def hear(self) -> Sound | None:
        """What its microphone has heard since it was last asked, or None."""
        raise NotImplementedError("hear() is not written yet")

    # ------------------------------------------------------------------------------------ a body with lights

    def light(self, manner: Manner) -> None:
        """Show a manner on its lights or its face: a colour, a rhythm, a tempo."""
        raise NotImplementedError("light() is not written yet")

    # command(raw) is for whatever this body has that the sheet cannot say. Leave it out unless it has. No
    # action and nothing in the body program can reach it: only your own code, holding this driver.

    # ------------------------------------------------------------------------------------------------ inside

    def _refuse_outside_range(self, targets: Mapping[str, float]) -> None:
        """Rule 2: refuse a target outside the sheet's range, by this driver's own table."""
        if not isinstance(targets, Mapping) or not targets:
            raise Refused("a move needs at least one joint")
        for id, angle in targets.items():
            limits = self._range.get(id) if isinstance(id, str) else None
            if limits is None:
                raise Refused(f"it has no joint '{id}'")
            if isinstance(angle, bool) or not isinstance(angle, (int, float)) or not math.isfinite(angle):
                raise Refused(f"{id}: an angle is a number of degrees")
            if angle < limits[0] or angle > limits[1]:
                raise Refused(f"{id}: {angle:g} is outside {limits[0]:g} to {limits[1]:g} degrees")
