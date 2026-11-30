"""The repertoire: everything this body can do, and how far each thing is trusted (the design book, Part 5).

It is the only vocabulary the body accepts. It is made from the sheet's actions and any the body has learned since,
**checked whole when the body starts**: an action that cannot be run (a routine the driver does not have, a generator
nothing here can play, a posture no action leads to) stops the start, with every problem said.

- **Any spelling finds an action**: its name or one of its other spellings, without regard to case, a space or a
  hyphen read as an underscore.
- **Postures are a graph the body program walks by itself**: asked for an action that starts sitting while it
  stands, it sits first (`way`). Only trusted actions that change posture, and that stay inside the body, are walked.
- **Trust** (Part 5, "Where an action comes from"): a *given* action is trusted; a *shown* one once a person has
  watched it run cleanly; a *tried*, *found* or *joined* one after ten clean runs with a person watching. A person
  can trust one sooner, pin one so that it is always offered, or have the body forget one. Each change is written
  down with its date.

What the body learns of its actions is kept in a LEDGER, a file in the body's own state folder, given by its
configuration and never kept in the repository. The sheet's `knows` is what came with the body; the ledger is what
happened since.
"""

from __future__ import annotations

import heapq
import json
import math
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from ..sheet import Action, Sheet

CLEAN_TO_TRUST = 10  # clean runs, with a person watching, that make an untrusted action trusted
INSIDE = ("gesture", "sound", "travel", "asks")  # the classes that stay inside the body; HANDS' four reach out
_SPLIT = re.compile(r"[\s\-_]+")


class RepertoireError(ValueError):
    """The repertoire is not whole: the body does not start."""

    def __init__(self, problems: list[str]):
        super().__init__("\n".join(problems))
        self.problems = problems


def spelling(name: str) -> str:
    return "_".join(w for w in _SPLIT.split(name.strip()) if w).upper()


def quickest(steps: Iterable[Action], here: str, there: str) -> list[Action] | None:
    """The actions leading from one posture to another in the least expected time, the fewest of them when two
    ways take as long."""
    steps = list(steps)
    best: dict[str, tuple[int, int]] = {here: (0, 0)}
    queue: list[tuple[int, int, int, str, list[Action]]] = [(0, 0, 0, here, [])]
    count = 0
    while queue:
        ms, n, _, at, path = heapq.heappop(queue)
        if at == there:
            return path
        if (ms, n) > best.get(at, (ms, n)):
            continue
        for a in steps:
            if at not in a.starts or a.ends is None:
                continue
            cost = (ms + max(1, a.ms), n + 1)
            if cost < best.get(a.ends, (math.inf, math.inf)):
                best[a.ends] = cost
                count += 1
                heapq.heappush(queue, (*cost, count, a.ends, path + [a]))
    return None


@dataclass
class Standing:
    """What the body has learned of one action since it came: kept in the ledger."""

    runs: int = 0
    clean: int = 0
    watched_clean: int = 0  # clean runs a person was there for
    trusted: bool | None = None  # a person's word; None leaves it to its origin and its runs
    pinned: bool = False
    forgotten: bool = False
    history: list[list[str]] = field(default_factory=list)  # [when, what happened], oldest first


class Ledger:
    """The standing of every action, in a JSON file of the body's own. Without a file it is kept in memory only."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path is not None else None
        self._all: dict[str, Standing] = {}
        if self.path is not None and self.path.is_file():
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            for name, d in raw.get("actions", {}).items():
                self._all[name] = Standing(**{k: v for k, v in d.items() if k in Standing.__dataclass_fields__})

    def of(self, name: str) -> Standing:
        return self._all.setdefault(name, Standing())

    def keep(self) -> None:
        """Write the ledger whole: to a new file beside it, then in its place, so it is never half written."""
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        body = json.dumps({"actions": {n: asdict(s) for n, s in sorted(self._all.items())}}, indent=1)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".ledger-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(body + "\n")
        os.replace(tmp, self.path)


class Repertoire:
    def __init__(
        self,
        sheet: Sheet,
        natives: Iterable[str] = (),
        generators: Iterable[str] = (),
        learned: Iterable[Action] = (),
        ledger: Ledger | None = None,
    ):
        """`natives` are the driver's own routines, `generators` the patterns the body program can play (none
        yet), `learned` the actions the body has learned since it came, from its own state folder."""
        self.sheet = sheet
        self.ledger = ledger or Ledger()
        self._all: list[Action] = list(sheet.actions)
        self._by: dict[str, Action] = {}
        problems: list[str] = []
        for action in sheet.actions:
            for n in (action.name, *action.also):
                self._by[spelling(n)] = action
        for action in learned:
            taken = [n for n in (action.name, *action.also) if spelling(n) in self._by]
            if taken:
                problems.append(f"{action.name}: '{taken[0]}' is already the name of one of its actions")
                continue
            if action.origin == "given":
                problems.append(f"{action.name}: a learned action's origin is shown, tried, found or joined")
                continue
            self._all.append(action)
            for n in (action.name, *action.also):
                self._by[spelling(n)] = action
        problems += self._whole(set(natives), set(generators))
        if problems:
            raise RepertoireError(problems)

    # ------------------------------------------------------------------------------------------ finding

    def action(self, name: str) -> Action | None:
        """An action by any of its spellings; a forgotten one is not found."""
        action = self._by.get(spelling(name)) if isinstance(name, str) else None
        if action is None or self.ledger.of(action.name).forgotten:
            return None
        return action

    @property
    def actions(self) -> list[Action]:
        return [a for a in self._all if not self.ledger.of(a.name).forgotten]

    def way(self, here: str, there: str) -> list[Action] | None:
        """The quickest way from one posture to another, by what each action is expected to take: trusted actions
        that change posture and stay inside the body. Asked to sit, it sits; it does not pray its way there.
        None when there is no such way."""
        if here == there:
            return []
        steps = [a for a in self.actions if a.ends is not None and a.klass in INSIDE and self.trusted(a.name)]
        return quickest(steps, here, there)

    # -------------------------------------------------------------------------------------------- trust

    def trusted(self, name: str) -> bool:
        action = self.action(name)
        if action is None:
            return False
        s = self.ledger.of(action.name)
        if s.trusted is not None:
            return s.trusted
        if action.origin == "given":
            return True
        if action.origin == "shown":
            return s.watched_clean >= 1
        return s.watched_clean >= CLEAN_TO_TRUST

    def ran(self, name: str, clean: bool, watched: bool, when: datetime | None = None) -> None:
        """An action ran: cleanly or not, with a person watching or not."""
        action = self._must(name)
        s = self.ledger.of(action.name)
        before = self.trusted(action.name)
        s.runs += 1
        if clean:
            s.clean += 1
            if watched:
                s.watched_clean += 1
        if not before and self.trusted(action.name):
            self._said(s, when, f"trusted after {s.watched_clean} clean run(s) with a person watching")
        self.ledger.keep()

    def trust(self, name: str, trusted: bool = True, when: datetime | None = None) -> None:
        """A person's word: trust it now, or take trust back."""
        s = self.ledger.of(self._must(name).name)
        s.trusted = trusted
        self._said(s, when, "trusted by a person" if trusted else "trust taken back by a person")
        self.ledger.keep()

    def pin(self, name: str, pinned: bool = True, when: datetime | None = None) -> None:
        """Pinned, it is always offered to the daemon."""
        s = self.ledger.of(self._must(name).name)
        s.pinned = pinned
        self._said(s, when, "pinned" if pinned else "unpinned")
        self.ledger.keep()

    def pinned(self) -> list[Action]:
        return [a for a in self.actions if self.ledger.of(a.name).pinned]

    def forget(self, name: str, when: datetime | None = None) -> None:
        """The body forgets it: it is no longer offered, found or walked. Its history is kept."""
        s = self.ledger.of(self._must(name).name)
        s.forgotten = True
        self._said(s, when, "forgotten")
        self.ledger.keep()

    # ------------------------------------------------------------------------------------------- inside

    def _must(self, name: str) -> Action:
        action = self.action(name)
        if action is None:
            raise KeyError(f"it has no action '{name}'")
        return action

    @staticmethod
    def _said(s: Standing, when: datetime | None, what: str) -> None:
        at = (when or datetime.now(timezone.utc)).isoformat(timespec="seconds")
        s.history.append([at, what])

    def _whole(self, natives: set[str], generators: set[str]) -> list[str]:
        """Every action can be run, and every posture an action starts in can be reached from where it settles."""
        problems = []
        for a in self._all:
            if a.does.form == "native" and a.does.native not in natives:
                problems.append(f"{a.name}: '{a.does.native}' is not one of the driver's routines")
            elif a.does.form == "generator" and a.does.generator not in generators:
                problems.append(f"{a.name}: nothing in the body program plays the generator '{a.does.generator}'")
            elif a.does.form == "reads" and self.sheet.sense(a.does.reads) is None:
                problems.append(f"{a.name}: it has no sense '{a.does.reads}'")
        if not problems:
            for a in self._all:
                if a.klass not in INSIDE:
                    continue
                if not any(self.way(self.sheet.settle, s) is not None for s in a.starts):
                    problems.append(f"{a.name}: no way from '{self.sheet.settle}' to where it starts ({', '.join(a.starts)})")
        return problems
