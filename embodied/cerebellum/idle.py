"""The idle layer: quiet movement under every action, so the body never looks switched off (the design book, Part 5).

Breathing, a glance toward a sound, a small sway as it speaks. It **yields to any action that needs the channel** and
**is frozen while the body listens**, because servos are loud and the microphone is inches away.

Which joints do what is read from the sheet's frame, never from a kind of body:

    the glance    a joint turning about `yaw`, on a link that starts at the front of the body
    the sway      a joint turning about `roll`, on that same front chain
    the breath    a joint turning about `pitch`, on that same front chain

A body whose frame has none of these has no idle movement; its lights may still breathe.
"""

from __future__ import annotations

import math
from typing import Iterable, Mapping

from ..sheet import Link, Sheet
from .manner import EVEN, Feeling

BREATH_S, BREATH_DEG = 4.0, 2.0  # DRAFT: a breath every four seconds, two degrees deep
SWAY_S, SWAY_DEG = 1.6, 3.0  # DRAFT: while it speaks
GLANCE_DEG = 35.0  # DRAFT: as far as a glance turns toward a sound


def _front_chain(links: Iterable[Link]) -> list[Link]:
    """The links hung, one from another, from the body's foremost link that has no foot below it."""
    links = list(links)
    feet_roots = set()
    by_id = {l.id: l for l in links}
    for l in links:
        if l.foot:
            root = l
            while root.parent != "body" and root.parent in by_id:
                root = by_id[root.parent]
            feet_roots.add(root.id)
    roots = [l for l in links if l.parent == "body" and l.id not in feet_roots and l.at_m[0] > 0]
    if not roots:
        return []
    chain, at = [], max(roots, key=lambda l: l.at_m[0])
    while at is not None:
        chain.append(at)
        at = next((l for l in links if l.parent == at.id), None)
    return chain


class Idle:
    def __init__(self, sheet: Sheet):
        self.sheet = sheet
        chain = _front_chain(sheet.frame.links) if sheet.frame else []
        by_axis = {}
        for link in chain:
            if link.joint and link.axis not in by_axis:
                by_axis[link.axis] = link.joint
        self.glance, self.sway, self.breath = by_axis.get("yaw"), by_axis.get("roll"), by_axis.get("pitch")
        self.listening = False
        self.speaking = False
        self.toward: float | None = None  # the bearing of the last sound, in degrees, or None

    def frozen(self) -> bool:
        return self.listening

    def targets(self, t: float, base: Mapping[str, float], busy: Iterable[str] = (),
                feeling: Feeling = EVEN) -> dict[str, float]:
        """Where the idle layer would have its joints at time `t` (seconds), around `base`, leaving alone every
        joint on a busy channel. Empty while it listens."""
        if self.listening:
            return {}
        busy = set(busy)
        out: dict[str, float] = {}

        def put(id: str | None, offset: float) -> None:
            joint = self.sheet.joint(id) if id else None
            if joint is None or joint.channel in busy:
                return
            here = float(base.get(id, joint.rest))
            out[id] = max(joint.min, min(joint.max, here + offset))

        size, tempo = feeling.size, feeling.tempo
        put(self.breath, BREATH_DEG * size * math.sin(2 * math.pi * t * tempo / BREATH_S))
        if self.speaking:
            put(self.sway, SWAY_DEG * size * math.sin(2 * math.pi * t * tempo / SWAY_S))
        if self.toward is not None and self.glance:
            joint = self.sheet.joint(self.glance)
            if joint is not None and joint.channel not in busy:
                out[self.glance] = max(joint.min, min(joint.max, max(-GLANCE_DEG, min(GLANCE_DEG, self.toward))))
        return out
