"""The format's reader: a model's answer, as it streams, into beats (the design book, Part 6).

    answer  =  ( words | "{" NAME args "}" )*

A name in braces is an action; everything else is spoken. The reader is fed the answer a piece at a time, as the
model writes it, and hands back each beat the moment it is whole: a SAY at the end of a sentence, a DO at its closing
brace. Performing them, in order, is another part's work (B-11).

The rules, each held by a golden test (`tests/test_reader.py`):

- **An action happens at the place it is written**: the words before it are a beat of their own.
- **Names are matched without regard to case**, and a space or a hyphen is read as an underscore, so `{shake paw}`
  is SHAKE_PAW. An action's other spellings (`also`) are names too. Where the first words of a tag are a known name,
  the rest are its arguments: `{WALK forward 3}`.
- **Arguments are checked against the action's record.** A number out of range is brought to the nearest allowed
  one, a word not in its list takes the default, a missing one takes its default, and one too many is let go. Each
  change is written down in `adjusted`.
- **An unknown name is dropped**, logged and counted in `dropped`, and the words on either side close up.
- **A brace that never closes** is read as words, with the brace taken out. A closing brace with none open is
  taken out.
- **Nothing in braces ever reaches the voice.**
- **RoverByteOS's forms still read**: `["sit"]` is the action SIT and `<"curious">` a MOOD beat. A mood it is
  handed may also be written in braces, `{CURIOUS}`, and is a MOOD beat too.
- **A model's tool calls** become DO beats at the place in the answer where each was made (`Reader.call`).
- **For a small model, a grammar** (llama.cpp's GBNF) made from the actions it is offered holds its output to them:
  it cannot write a name that is not in its list (`grammar`).

The reader knows nothing of any body: it is handed the actions it may name, as records (embodied.sheet's `Action`,
or anything with a `name`, its `also` and its `takes`). Nothing a model wrote reaches anything but this matching.
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Protocol, Sequence

log = logging.getLogger(__name__)

SENTENCE_END = re.compile(r"[.!?…][\"')\]]*\s+$")  # a sentence has ended when its stop is followed by a space
OLD_FORMS = re.compile(r'\[\s*"([^"\[\]{}]+)"\s*\]|<\s*"([^"<>{}]+)"\s*>')  # ["sit"] and <"curious">
SPACE = re.compile(r"\s+")
NAME_SPLIT = re.compile(r"[\s\-_]+")
NUMBER = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$")


class Takes(Protocol):
    name: str
    default: float | str
    min: float | None
    max: float | None
    one_of: tuple[str, ...]


class Record(Protocol):
    """All the reader needs of an action."""

    name: str
    also: tuple[str, ...]
    takes: tuple[Takes, ...]


# --------------------------------------------------------------------------------------------- the beats


@dataclass(frozen=True)
class Say:
    """Words for the voice. Never holds a brace."""

    text: str


@dataclass(frozen=True)
class Do:
    """An action, by its own name, with its arguments checked; `written` is the tag as the model wrote it."""

    name: str
    args: Mapping[str, float | str] = field(default_factory=dict)
    written: str = ""


@dataclass(frozen=True)
class Mood:
    """RoverByteOS's `<"curious">`: a feeling to show, not an action."""

    word: str


Beat = Say | Do | Mood


@dataclass(frozen=True)
class Adjusted:
    """One argument the reader changed: what was given, and what is used."""

    name: str
    argument: str
    given: str
    used: float | str | None


# ------------------------------------------------------------------------------------------------- reading


def spelling(text: str) -> str:
    """A name as it is matched: capitals, with an underscore wherever a space, a hyphen or an underscore was."""
    return "_".join(w for w in NAME_SPLIT.split(text.strip()) if w).upper()


class Reader:
    """Reads one answer. Feed it the answer as it arrives; each call hands back the beats that are whole."""

    def __init__(self, repertoire: Iterable[Record], moods: Iterable[str] = ()):
        """`moods` are the manner beats it may name in braces, `{CURIOUS}`; an action of the same name wins."""
        self._moods = {spelling(m) for m in moods if isinstance(m, str)}
        self._known: dict[str, Record] = {}
        for action in repertoire:
            for name in (action.name, *getattr(action, "also", ())):
                self._known[spelling(name)] = action
        self._words = ""  # words waiting to be said
        self._tag: str | None = None  # inside braces: what has been written there so far
        self.dropped: list[str] = []  # each tag whose name it did not know, as it was written
        self.adjusted: list[Adjusted] = []

    def feed(self, text: str) -> list[Beat]:
        out: list[Beat] = []
        for ch in text:
            if self._tag is None:
                if ch == "{":
                    self._tag = ""
                elif ch == "}":
                    continue  # a closing brace with none open is taken out
                else:
                    self._words += ch
                    if ch.isspace() and SENTENCE_END.search(self._words):
                        out += self._said()
            elif ch == "}":
                out += self._closed(self._tag)
                self._tag = None
            elif ch == "{":
                self._words += self._tag  # the brace before never closed: what it held is words
                self._tag = ""
            else:
                self._tag += ch
        return out

    def call(self, name: str, args: Mapping[str, Any] | None = None) -> list[Beat]:
        """A tool call, made at this point in the answer: a DO beat here, read by the same rules as a tag."""
        action = self._known.get(spelling(name)) if isinstance(name, str) else None
        written = f"{name}({args or {}})"
        if action is None:
            self._drop(written)
            return []
        given = {str(k): v for k, v in (args or {}).items()}
        return self._said() + [Do(action.name, self._checked(action, [], given), written)]

    def finish(self) -> list[Beat]:
        """The answer has ended: a brace still open is words, and the last words are said."""
        if self._tag is not None:
            self._words += self._tag
            self._tag = None
        return self._said()

    # --------------------------------------------------------------------------------------------- inside

    def _closed(self, tag: str) -> list[Beat]:
        written = "{" + tag + "}"
        tokens = tag.split()
        for k in range(len(tokens), 0, -1):  # the longest run of first words that is a name
            action = self._known.get(spelling(" ".join(tokens[:k])))
            if action is not None:
                positional, named = [], {}
                for token in tokens[k:]:
                    key, eq, value = token.partition("=")
                    if eq and any(t.name == key for t in action.takes):
                        named[key] = value
                    else:
                        positional.append(token)
                args = self._checked(action, positional, named)
                return self._said() + [Do(action.name, args, written)]
        if len(tokens) == 1 and spelling(tokens[0]) in self._moods:
            return self._said() + [Mood(tokens[0].strip().lower())]
        self._drop(written)
        return []

    def _drop(self, written: str) -> None:
        self.dropped.append(written)
        log.info("an action it does not have was dropped: %s", written)

    def _checked(self, action: Record, positional: list[str], named: dict[str, Any]) -> dict[str, float | str]:
        out: dict[str, float | str] = {}
        rest = list(positional)
        for t in action.takes:
            if t.name in named:
                given = named.pop(t.name)
            elif rest:
                given = rest.pop(0)
            else:
                out[t.name] = t.default
                continue
            out[t.name] = self._one(action, t, given)
        for left in rest:
            self.adjusted.append(Adjusted(action.name, "", str(left), None))  # one too many: let go
        for key, value in named.items():
            self.adjusted.append(Adjusted(action.name, str(key), str(value), None))
        return out

    def _one(self, action: Record, t: Takes, given: Any) -> float | str:
        if t.one_of:
            word = str(given).strip().lower()
            if word in t.one_of:
                return word
            self.adjusted.append(Adjusted(action.name, t.name, str(given), t.default))
            return t.default
        number = _number(given)
        if number is None:
            self.adjusted.append(Adjusted(action.name, t.name, str(given), t.default))
            return t.default
        used = min(max(number, t.min), t.max)
        used = int(used) if float(used).is_integer() and _whole(t) else used
        if used != number:
            self.adjusted.append(Adjusted(action.name, t.name, str(given), used))
        return used

    def _said(self) -> list[Beat]:
        """The words waiting, as beats: SAY for words, and RoverByteOS's forms among them."""
        text, self._words = self._words, ""
        out: list[Beat] = []
        at = 0
        for m in OLD_FORMS.finditer(text):
            out += _say(text[at : m.start()])
            if m.group(1) is not None:
                action = self._known.get(spelling(m.group(1)))
                if action is None:
                    self._drop(m.group(0))
                else:
                    out += [Do(action.name, self._checked(action, [], {}), m.group(0))]
            else:
                out.append(Mood(m.group(2).strip().lower()))
            at = m.end()
        out += _say(text[at:])
        return _joined(out)


def read(answer: str, repertoire: Iterable[Record]) -> tuple[list[Beat], Reader]:
    """A whole answer at once: its beats, and the reader, which says what was dropped and what was changed."""
    reader = Reader(repertoire)
    return reader.feed(answer) + reader.finish(), reader


def read_calls(events: Iterable[str | tuple[str, Mapping[str, Any]]], repertoire: Iterable[Record]) -> tuple[list[Beat], Reader]:
    """An answer that came as text and tool calls, in the order the model made them: each string is text, each
    (name, arguments) a call."""
    reader = Reader(repertoire)
    beats: list[Beat] = []
    for event in events:
        if isinstance(event, str):
            beats += reader.feed(event)
        else:
            name, args = event
            beats += reader.call(name, args)
    return beats + reader.finish(), reader


# ------------------------------------------------------------------------------------------------ grammar


def grammar(repertoire: Sequence[Record]) -> str:
    """A GBNF grammar (llama.cpp's) for an answer that may name only these actions, by their own names, each with
    its arguments in order: a small model held to it cannot write a name that is not in its list."""
    actions = sorted(repertoire, key=lambda a: a.name)
    lines = [
        "root   ::= item*",
        "item   ::= words | action",
        'words  ::= [^{}]+',
        "action ::= \"{\" (" + " | ".join(_rule(a) for a in actions) + ") \"}\"" if actions else 'action ::= "{" "}"',
    ]
    for a in actions:
        parts = [f'"{a.name}"']
        for t in a.takes:
            if t.one_of:
                parts.append('(" " (' + " | ".join(f'"{w}"' for w in t.one_of) + "))?")
            else:
                parts.append('(" " ' + ("int" if _whole(t) else "num") + ")?")
        lines.append(f"{_rule(a)} ::= " + " ".join(parts))
    lines += [
        'int    ::= "-"? [0-9]+',
        'num    ::= "-"? [0-9]+ ("." [0-9]+)?',
    ]
    return "\n".join(lines) + "\n"


def _rule(action: Record) -> str:
    return "a-" + action.name.lower().replace("_", "-")


# ------------------------------------------------------------------------------------------------ helpers


def _say(text: str) -> list[Beat]:
    words = SPACE.sub(" ", text).strip()
    return [Say(words)] if words else []


def _joined(beats: list[Beat]) -> list[Beat]:
    """Words on either side of something taken out close up: two SAYs in a row are one."""
    out: list[Beat] = []
    for b in beats:
        if isinstance(b, Say) and out and isinstance(out[-1], Say):
            out[-1] = Say(out[-1].text + " " + b.text)
        else:
            out.append(b)
    return out


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    text = str(value).strip()
    return float(text) if NUMBER.match(text) else None


def _whole(t: Takes) -> bool:
    return all(isinstance(v, int) or (isinstance(v, float) and v.is_integer()) for v in (t.min, t.max, t.default))
