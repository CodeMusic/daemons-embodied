"""Every line handed to a voice is made sayable first (the companion's `sayable()`, in this repository's own words).

DAEMONS is said DAY-mons, so a voice is never handed the word as it is written: *daemon* becomes *daymon*, keeping
its capitals, wherever it stands in a word (daemons, daemonic, DAEMONS). Nothing in braces reaches here: the reader
has taken every tag out already.
"""

from __future__ import annotations

import re

_WORD = re.compile(r"daemon", re.IGNORECASE)


def _keep_case(found: str, said: str) -> str:
    if found.isupper():
        return said.upper()
    if found[0].isupper():
        return said[0].upper() + said[1:]
    return said


def sayable(text: str) -> str:
    return _WORD.sub(lambda m: _keep_case(m.group(0), "daymon"), text)
