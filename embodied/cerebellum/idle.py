"""The idle layer: quiet movement under every action, so the body never looks switched off (the design book, Part 5).

Breathing, a glance toward a sound, a small sway as it speaks. It **yields to any action that needs the channel** and
**is frozen while the body listens**, because servos are loud and the microphone is inches away.

Which joints do what is read from the sheet's frame, never from a kind of body:

    the glance    a joint turning about `yaw`, on a link that starts at the front of the body
    the sway      a joint turning about `roll`, on that same front chain
    the breath    a joint turning about `pitch`, on that same front chain

A body whose frame has none of these has no idle movement; its lights may still breathe.

`Idle` says where the joints would be; `Layer` sends them there, on a thread of its own. After STOP it is still until
the next action runs, and it is still while the cell is low or the body too warm.
"""

from __future__ import annotations

import logging
import math
import threading
from typing import Any, Iterable, Mapping

from ..sheet import Link, Sheet
from .manner import EVEN, Feeling

log = logging.getLogger(__name__)

BREATH_S, BREATH_DEG = 4.0, 2.0  # DRAFT: a breath every four seconds, two degrees deep
SWAY_S, SWAY_DEG = 1.6, 3.0  # DRAFT: while it speaks
GLANCE_DEG = 35.0  # DRAFT: as far as a glance turns toward a sound
GLANCE_S = 3.0  # DRAFT: how long it looks that way
IDLE_SPEED = 60.0  # DRAFT: degrees a second, the quickest an idle move ever is
PASS_S = 0.1
START_S = 3.0  # the body has just been settled: let it arrive first
SMALL_DEG = 0.2  # a joint that would move less than this is let be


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


class Layer:
    """The idle layer, running: it hands the body its small moves between and under the actions."""

    def __init__(self, program: Any):
        """`program` is the body program: its `idle`, its engine, its gate, its clock and its hold on the driver."""
        self._p = program
        self._again = 0.0  # when the last idle move has arrived
        self._looked: float | None = None  # when the sound it is looking toward was heard
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def notice(self, event: Any) -> None:
        """An event from the senses: a sound is looked toward for a little while."""
        deg = event.detail.get("deg") if event.name == "HEARD" else None
        if deg is None:
            return
        self._p.idle.toward = (float(deg) + 180) % 360 - 180
        self._looked = self._p.clock.now()

    def tick(self) -> dict[str, float]:
        """One pass. Returns what it sent."""
        p, now = self._p, self._p.clock.now()
        if self._looked is not None and now - self._looked > GLANCE_S:
            p.idle.toward = self._looked = None
        if p.still or p.gate.resting or p.gate.low_cell or p.idle.frozen() or now < self._again:
            return {}
        engine = p.engine
        with engine.idle_lock:
            busy = engine.playing
            want = p.idle.targets(now, engine.pose, busy, p.feeling)
            for id in list(engine.idled):  # what it no longer moves goes back to where its posture has it
                if id not in want and p.sheet.joint(id).channel not in busy:
                    want[id] = engine.pose[id]
            here = {**engine.pose, **engine.idled}
            sent = {id: a for id, a in want.items() if abs(a - here[id]) >= SMALL_DEG}
            if not sent or p.still:
                return {}
            s = max(abs(a - here[id]) / min(IDLE_SPEED, p.sheet.joint(id).top_speed or IDLE_SPEED) for id, a in sent.items())
            ms = max(int(PASS_S * 1000), math.ceil(s * 1000))
            p.body.move(sent, ms)
            self._again = now + ms / 1000
            for id, a in sent.items():
                if a == engine.pose[id]:
                    engine.idled.pop(id, None)
                else:
                    engine.idled[id] = a
            return sent

    def start(self) -> None:
        if self._thread is None and any((self._p.idle.glance, self._p.idle.sway, self._p.idle.breath)):
            self._stop.clear()
            self._again = self._p.clock.now() + START_S
            self._thread = threading.Thread(target=self._run, name="body-idle", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(1.0)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(PASS_S):
            try:
                self.tick()
            except Exception:
                log.exception("an idle move failed; the next pass goes on")
