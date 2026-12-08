"""Performing an answer (the design book, Part 6): beats cut as they arrive and sent on at once, in order.

1. **Cut as it arrives.** The reader closes a SAY at the end of a sentence and a DO at its brace; each is performed
   the moment it is whole, so the body is moving and speaking before the model has finished.
2. **Each DO goes through the gate**: it is handed to the body program, which asks the gate and plays what passes.
3. **Each SAY goes to the voice**, made sayable first (DAY-mon), a sentence at a time.
4. **Order is kept.** A beat starts when the beat before allows: after a SAY when its sound has finished, after a DO
   that holds when the movement has finished, after a DO that flows at once.
5. **Only what was actually said and done is remembered** (`Performance.said`, `.done`): the words that reached the
   speaker and the actions that ran, not the ones that were planned.

**An action that asks** (`{LOOK}`) is performed after the beats before it, and its reading ends this part of the
answer: the turn hands it back to the model as a tool's result, and the model writes the rest (`Performance.asked`).

**Spoken over**, in two stages: a sound that might be speech lowers the voice to a quarter and freezes the idle layer
(`heard_maybe`); confirmed speech stops the voice, lets an action marked `finish` complete, brings any other to rest,
drops the beats still waiting and listens (`heard_speech`). A short "mm" or "yes" is not an interruption. "Stop" is
not one either: it is the reflex, and is the body program's. Whoever holds a performer hooks its `halt` to that
reflex, so that STOP ends the whole answer: nothing after it is said, and nothing after it moves the body.

The performer knows no body. It is handed the actions it may name (records, as the reader takes them), a voice and
the body program's client, each by what it does.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Protocol

from ..words.sayable import sayable
from .reader import Do, Mood, Reader, Record, Say

DUCKED = 0.25  # the voice's level while a sound might be speech
# The user's, 2026-12-07: words said over the daemon that are listening, not interrupting.
BACKCHANNEL = {"mm", "mmm", "mhm", "uh huh", "yes", "yeah", "yep", "ok", "okay", "right", "sure", "oh", "ah", "aha", "hm", "hmm"}
FLOW_WAIT_S = 30.0  # the longest the end of a performance waits for a flowing action to finish


class Voice(Protocol):
    def say(self, text: str) -> str: ...  # blocks until played; returns the words that reached the speaker
    def duck(self, level: float) -> None: ...  # 1 is its own level
    def cut(self) -> None: ...  # stop at once, from any thread


class Done(Protocol):
    name: str
    ran: bool
    reading: Any


class Handle(Protocol):
    holds: bool
    asks: bool

    def wait(self, timeout: float | None = None) -> Done | None: ...


class Body(Protocol):
    """The body program, as its client sees it."""

    def do(self, name: str, args: Mapping[str, Any] | None = None, written: str = "", by: str = "model",
           asked: str = "") -> Handle: ...
    def mood(self, word: str) -> None: ...
    def interrupt(self) -> None: ...
    def listening(self, on: bool) -> None: ...
    def speaking(self, on: bool) -> None: ...


@dataclass
class Performance:
    """What became of one answer, or of the part of it before an action that asks."""

    said: list[str] = field(default_factory=list)  # the words that reached the speaker
    done: list[str] = field(default_factory=list)  # the actions that ran
    asked: tuple[str, Any] | None = None  # an action that asks, and its reading, to go back to the model
    cut: bool = False  # spoken over: the model should stop writing and the body listen
    dropped: list[str] = field(default_factory=list)  # tags it did not know, as written

    @property
    def remembered(self) -> str:
        """The words the daemon remembers saying, in order. The actions that ran are `done`."""
        return " ".join(self.said)


def backchannel(text: str) -> bool:
    words = re.sub(r"[^a-z ]", "", str(text).lower()).strip()
    return words in BACKCHANNEL


class Performer:
    def __init__(self, voice: Voice, body: Body, actions: Iterable[Record], moods: Iterable[str] = (),
                 by: str = "model", asked: str = ""):
        """`by` is whose words these are: a model's, unless a person typed them. `asked` is what was said to the
        daemon, for the two minds that must agree with what a model proposes (B-40)."""
        self._by, self._asked = by, asked
        self._voice = voice
        self._body = body
        self._actions = list(actions)
        self._moods = list(moods)
        self._cut = threading.Event()
        self._halted = threading.Event()  # STOP: not cleared until the answer it ended is over

    # ------------------------------------------------------------------------------------- performing

    def perform(self, answer: Iterable[str | tuple[str, Mapping[str, Any]]]) -> Performance:
        """Perform an answer as it streams: each piece is text, or a tool call `(name, args)` made at that point.
        Returns at its end, at an action that asks, or when it is spoken over."""
        self._cut.clear()  # STOP, if it came first, is `_halted` and stands
        reader = Reader(self._actions, self._moods)
        out = Performance()
        flowing: list[Handle] = []
        try:
            for piece in answer:
                if self._over():
                    break
                beats = reader.call(*piece) if isinstance(piece, tuple) else reader.feed(piece)
                if self._beats(beats, out, flowing):
                    break
            else:
                if not self._over():
                    self._beats(reader.finish(), out, flowing)
            for h in flowing:  # what flowed is remembered once it has run
                d = h.wait(FLOW_WAIT_S)
                if d is not None and d.ran:
                    out.done.append(d.name)
        finally:
            self._body.speaking(False)
        out.cut = self._over()
        self._halted.clear()
        out.dropped = list(reader.dropped)
        return out

    def _beats(self, beats: list, out: Performance, flowing: list[Handle]) -> bool:
        """Perform some beats in order. True when this part of the answer has ended (asked, or cut)."""
        for beat in beats:
            if self._over():
                return True
            if isinstance(beat, Say):
                self._body.speaking(True)
                try:
                    heard = self._voice.say(sayable(beat.text))
                finally:
                    self._body.speaking(False)
                if heard:
                    out.said.append(heard)
            elif isinstance(beat, Mood):
                self._body.mood(beat.word)
            elif isinstance(beat, Do):
                handle = self._body.do(beat.name, beat.args, beat.written, by=self._by, asked=self._asked)
                if handle.holds or handle.asks:
                    d = handle.wait()
                    if d is not None and d.ran:
                        out.done.append(d.name)
                        if handle.asks:
                            out.asked = (d.name, d.reading)
                            return True
                else:
                    flowing.append(handle)
        return self._over()

    def _over(self) -> bool:
        return self._cut.is_set() or self._halted.is_set()

    # -------------------------------------------------------------------------------------- spoken over

    def heard_maybe(self) -> None:
        """A sound that might be speech: the voice drops to a quarter, and the idle layer is still."""
        self._voice.duck(DUCKED)
        self._body.listening(True)

    def heard_nothing(self) -> None:
        """It was not speech, or it was only an "mm": carry on as before."""
        self._voice.duck(1.0)
        self._body.listening(False)

    def heard_speech(self, text: str = "") -> bool:
        """Confirmed speech. Returns whether it interrupted: an "mm" or a "yes" does not."""
        if text and backchannel(text):
            self.heard_nothing()
            return False
        self._cut.set()
        self._voice.cut()
        self._body.interrupt()
        self._body.listening(True)
        return True

    def halt(self) -> None:
        """STOP. The body program has halted the body already: this answer ends here, and its voice is cut."""
        self._halted.set()
        self._voice.cut()
