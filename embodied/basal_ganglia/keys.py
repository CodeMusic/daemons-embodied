"""The two keys: the gate's fifth question, asked only of what a model proposes (B-40; the user, 2026-12-06).

    5  AGREED?   do two independent minds both say yes?

One reads **what is asked**; the other, **what it would feel like to the people in the room**. Neither is shown the
other's answer. **One no stops it**, and a mind that is missing, fails, is late or does not answer plainly is a no.

What a person asks for and what the body does by reflex are not asked about, so both work with no model at all. STOP
is outside this as it is outside the gate: halting never needs agreement, and STOP ends a question that is open.

There is no model here. A mind is handed in (`turn/thinker/minds.py` makes the two): called with a `Proposal`, it
returns True, and only True is a yes.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

log = logging.getLogger(__name__)

MODEL, PERSON, REFLEX = "model", "person", "reflex"  # who proposes a beat
WAIT_S = 4.0  # DRAFT: a mind that has not answered by now has said no


@dataclass(frozen=True)
class Proposal:
    """What a mind is shown of one beat."""

    name: str
    says: str  # what the action does, in its record's own words
    klass: str
    args: Mapping[str, Any] = field(default_factory=dict)
    asked: str = ""  # what was said to the daemon, if it is known
    room: str = ""  # what is known of the room: the hour, quiet hours


Mind = Callable[[Proposal], bool]


class TwoKeys:
    def __init__(self, asked: Mind | None = None, felt: Mind | None = None, wait_s: float = WAIT_S):
        if asked is not None and asked is felt:
            raise ValueError("the two minds must be two: the same one was handed in twice")
        self._minds = {"what is asked": asked, "how it would feel": felt}
        self._wait_s = wait_s

    @property
    def held(self) -> bool:
        """Are there two minds to ask?"""
        return all(m is not None for m in self._minds.values())

    def agree(self, proposal: Proposal, cancel: threading.Event | None = None) -> tuple[bool, str]:
        """Ask both at once. Whether both said yes, and why not if they did not. `cancel` (STOP) ends it as a no."""
        if not self.held:
            return False, "two minds must agree, and there are not two to ask"
        changed = threading.Condition()
        answers: dict[str, bool] = {}

        def ask(which: str, mind: Mind) -> None:
            try:
                yes = mind(proposal) is True
            except Exception:
                log.exception("the mind reading %s failed: that is a no", which)
                yes = False
            with changed:
                answers[which] = yes
                changed.notify_all()

        for which, mind in self._minds.items():
            threading.Thread(target=ask, args=(which, mind), name="body-key", daemon=True).start()
        until = time.monotonic() + self._wait_s
        with changed:
            while True:
                if cancel is not None and cancel.is_set():
                    return False, "it was stopped while two minds were asked"
                no = next((w for w in self._minds if answers.get(w) is False), None)
                if no is not None:
                    return False, f"the mind reading {no} said no"
                if len(answers) == len(self._minds):
                    return True, ""
                left = until - time.monotonic()
                if left <= 0:
                    late = next(w for w in self._minds if w not in answers)
                    return False, f"the mind reading {late} did not answer"
                changed.wait(min(left, 0.05))
