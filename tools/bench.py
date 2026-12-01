"""The bench: what a person does with a body on the desk before its sheet is trusted (the design book, Part 12).

    python3 -m tools.bench wrappers/<body> report
    python3 -m tools.bench wrappers/<body> senses --seconds 30
    python3 -m tools.bench wrappers/<body> range lf_upper lf_lower        # or: range --channel legs
    python3 -m tools.bench wrappers/<body> sounds
    python3 -m tools.bench wrappers/<body> soak --minutes 10 SIT STAND WAG
    python3 -m tools.bench wrappers/<body> --option key=value --out bench.yaml report

    report   what answers: its status, each part, and each sense read once and held to its kind's units
    senses   each sense read again and again, and told whenever it changes: tip it, pat it, clap beside it, and
             learn which way its balance leans, which pad is which and which way its bearing counts
    range    a joint walked outward from its rest, a degree at a time, toward one end and then the other. Press
             Enter the moment it should go no further: it halts, the range it reached less a margin is its safe
             range, and it goes back to its rest. Never past the sheet's own range, which the driver still holds
    sounds   each sound it comes with, timed by how long its voice is busy: what the sheet's `knows` should say
    soak     the actions named, played in turn for some minutes with the sheet's rest between them, its heat and
             its cell written down after each: what its fur does to its servos' heat, and the rest that follows

Everything goes through the body program's hold on the driver (`Checked`), as every action does. The numbers it finds
are for the body's sheet; a person puts them there. It knows no kind of body.
"""

from __future__ import annotations

import argparse
import select
import sys
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

import yaml

from embodied import sheet as sheets
from embodied import wrapper
from embodied.clock import Clock
from embodied.driver import Checked
from tools.bodycheck import _Player

MARGIN_DEG = 5.0  # DRAFT: a joint's safe range ends this far inside where a person stopped it
STEP_DEG = 1.0
PAUSE_MS = 100  # between steps: ten degrees a second, slow enough to stop by hand
BACK_DPS = 30.0  # how fast it goes back to its rest
SOUND_WITHIN_S = 30.0  # a sound still playing after this is given up on


class Bench:
    def __init__(self, folder: str | Path, options: Mapping[str, Any] | None = None, clock: Clock | None = None):
        self.wrapper = wrapper.load(folder)
        self.sheet = self.wrapper.sheet
        self.clock = clock or Clock()
        self.driver = self.wrapper.driver(**dict(options or {}))
        self.body = Checked(self.sheet, self.driver)

    def __enter__(self) -> "Bench":
        self.body.connect()
        return self

    def __exit__(self, *exc: Any) -> None:
        try:
            self.body.stop()
        finally:
            self.body.close()

    # --------------------------------------------------------------------------------------------- report

    def report(self) -> dict:
        status = self.body.status()
        senses: dict[str, dict] = {}
        for s in self.sheet.senses:
            try:
                reading = self.body.sense(s.name)
            except Exception as e:  # noqa: BLE001 (a sense that does not answer is what a report is for)
                senses[s.name] = {"ok": False, "kind": s.kind, "why": f"{type(e).__name__}: {e}"}
                continue
            wrong = sheets.check_reading(self.sheet, s, reading)
            senses[s.name] = {"ok": not wrong, "kind": s.kind, "reading": _plain(reading), "why": "; ".join(wrong)}
        return {
            "body": self.sheet.name,
            "joints": len(self.sheet.joints),
            "actions": len(self.sheet.actions),
            "routines": sorted(self.driver.natives),
            "status": {
                "cell_v": status.cell_v,
                "cell_percent": status.cell_percent,
                "heat_c": status.heat_c,
                "upright": status.upright,
                "parts": dict(status.parts),
            },
            "senses": senses,
        }

    # --------------------------------------------------------------------------------------------- senses

    def senses(
        self,
        seconds: float = 30.0,
        only: Iterable[str] | None = None,
        tell: Callable[[str], None] = print,
        each: Callable[[], None] | None = None,
        every_s: float = 0.05,
    ) -> None:
        """Read each sense again and again, and tell each reading whenever it changes. `each` is called before
        every pass (a test's hand on the body)."""
        only = set(only) if only else None
        last: dict[str, str] = {}
        waited = 0.0
        while waited < seconds:
            if each is not None:
                each()
            for s in self.sheet.senses:
                if (only and s.name not in only) or s.kind == "sight":
                    continue  # a picture is never the same twice: `report` reads the eye once
                try:
                    line = _line(s.name, s.kind, self.body.sense(s.name))
                except Exception as e:  # noqa: BLE001
                    line = f"{s.name}: does not answer ({type(e).__name__}: {e})"
                if last.get(s.name) != line:
                    last[s.name] = line
                    tell(line)
            self.clock.sleep(every_s)
            waited += every_s

    # ---------------------------------------------------------------------------------------------- range

    def range(self, joint_id: str, stopped: Callable[[], bool], step: float = STEP_DEG, pause_ms: int = PAUSE_MS) -> dict:
        """Walk one joint outward from its rest, toward its max and then its min, until `stopped()` says a person
        stopped it or the sheet's own range ends. Returns its safe range, and where it was stopped."""
        joint = self.sheet.joint(joint_id) if isinstance(joint_id, str) else None
        if joint is None:
            raise ValueError(f"it has no joint '{joint_id}'")
        if step <= 0 or pause_ms < 1:
            raise ValueError("a step is more than nothing, and a pause at least a millisecond")
        found: dict[str, Any] = {"stopped_at": {}}
        for end, limit, way in (("max", float(joint.max), 1.0), ("min", float(joint.min), -1.0)):
            self._back(joint)
            angle = float(joint.rest)
            stopped_at: float | None = None
            while abs(limit - angle) > 1e-9:
                if stopped():
                    self.body.stop()  # first: the hand said so
                    stopped_at = angle
                    break
                angle = min(limit, angle + step) if way > 0 else max(limit, angle - step)
                self.body.move({joint.id: angle}, pause_ms)
                self.clock.sleep(pause_ms / 1000.0)
            if stopped_at is None:
                found[end] = limit
            else:  # a margin inside where it was stopped, and never past its rest
                safe = stopped_at - way * MARGIN_DEG
                found[end] = max(float(joint.rest), safe) if way > 0 else min(float(joint.rest), safe)
            found["stopped_at"][end] = stopped_at
        self._back(joint)
        return {"min": found["min"], "max": found["max"], "stopped_at": found["stopped_at"]}

    def _back(self, joint: Any) -> None:
        """Bring the joint back to its rest, gently, and wait until it is there."""
        pose = self.body.status().pose or {}
        here = pose.get(joint.id, joint.rest)
        ms = max(300, int(abs(here - joint.rest) / BACK_DPS * 1000))
        self.body.move({joint.id: float(joint.rest)}, ms)
        self.clock.sleep(ms / 1000.0)
        self._still()

    def _still(self, within_s: float = 10.0) -> None:
        waited = 0.0
        while self.body.status().moving and waited < within_s:
            self.clock.sleep(0.05)
            waited += 0.05

    # --------------------------------------------------------------------------------------------- sounds

    def sounds(self) -> dict[str, dict[str, int]]:
        """Each sound it comes with, timed by how long its voice is busy."""
        out: dict[str, dict[str, int]] = {}
        for action in self.sheet.actions:
            if action.klass != "sound" or action.does.form != "native":
                continue
            began = self.clock.now()
            self.body.run(action.does.native, action.arguments())
            while "voice" in self.body.status().moving and self.clock.now() - began < SOUND_WITHIN_S:
                self.clock.sleep(0.01)
            out[action.name] = {"ms": int(round((self.clock.now() - began) * 1000)), "sheet_ms": action.ms}
        return out

    # ----------------------------------------------------------------------------------------------- soak

    def soak(self, names: Iterable[str], minutes: float) -> list[dict]:
        """Play the actions named, in turn, for this many minutes, resting between them as the sheet says, and
        write down its heat and its cell after each."""
        actions = []
        for name in names:
            action = self.sheet.action(name)
            if action is None:
                raise ValueError(f"it has no action '{name}'")
            actions.append(action)
        if not actions:
            raise ValueError("a soak needs at least one action")
        ratio = self.sheet.limits.rest_ratio or 0.0
        player = _Player(self.sheet, self.body, self.clock)
        player.settle()
        log: list[dict] = []
        began = self.clock.now()
        n = 0
        while self.clock.now() - began < minutes * 60.0:
            action = actions[n % len(actions)]
            n += 1
            start = player.here if player.here in action.starts else action.starts[0]
            t0 = self.clock.now()
            if not player.go(start):
                raise ValueError(f"{action.name}: its actions offer no way to '{start}', where it starts")
            player.play(action)
            moved = round(self.clock.now() - t0, 2)
            rest = moved * ratio
            self.clock.sleep(rest)
            status = self.body.status()
            log.append(
                {
                    "at_s": round(self.clock.now() - began, 1),
                    "action": action.name,
                    "moved_s": moved,
                    "rested_s": rest,
                    "heat_c": status.heat_c,
                    "cell_v": status.cell_v,
                }
            )
        player.settle()
        return log


# ------------------------------------------------------------------------------------------------ in words


def report_lines(r: Mapping[str, Any]) -> list[str]:
    s = r["status"]
    lines = [
        f"{r['joints']} joint(s), {r['actions']} action(s), {len(r['routines'])} routine(s) of its maker's",
        f"cell {_said(s['cell_v'], ' V')} ({_said(s['cell_percent'], ' percent')}), heat {_said(s['heat_c'], ' C')}, "
        f"upright: {_said(s['upright'])}",
    ]
    quiet = sorted(name for name, ok in s["parts"].items() if not ok)
    lines.append("every part answers" if not quiet else "these parts do not answer: " + ", ".join(quiet))
    for name, v in r["senses"].items():
        if v["ok"]:
            lines.append(f"  {name} ({v['kind']}): {v['reading']}")
        else:
            lines.append(f"  {name} ({v['kind']}): DOES NOT READ RIGHT: {v['why']}")
    return lines


def _said(v: Any, unit: str = "") -> str:
    return "it cannot say" if v is None else f"{v}{unit}"


def _plain(reading: Any) -> Any:
    """A reading as something that can be printed and kept: a picture becomes its size."""
    if isinstance(reading, Mapping):
        return {k: _plain(v) for k, v in reading.items()}
    if isinstance(reading, (bytes, bytearray)):
        return f"{len(reading)} bytes"
    return reading


def _line(name: str, kind: str, reading: Any) -> str:
    """One reading as a line, rounded so that a still body reads the same twice."""
    if not isinstance(reading, Mapping):
        return f"{name}: {reading!r}"
    places = {"balance": 0, "range": 2, "cell": 1, "heat": 0}.get(kind)
    parts = []
    for key, value in reading.items():
        if isinstance(value, float) and places is not None:
            value = round(value, places) + 0.0
            value = int(value) if places == 0 else value
        parts.append(f"{key} {value}")
    return f"{name}: " + ", ".join(parts)


def _enter_pressed() -> bool:
    """Has the person pressed Enter? Never waits. With no keyboard to ask, nobody has."""
    try:
        if not sys.stdin.isatty():
            return False
        ready, _, _ = select.select([sys.stdin], [], [], 0)
    except (OSError, ValueError):
        return False
    if ready:
        sys.stdin.readline()
        return True
    return False


# ---------------------------------------------------------------------------------------------- by hand


def main(argv: list[str] | None = None, clock: Clock | None = None, options: Mapping[str, Any] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m tools.bench", description="A body on the bench (DRAFT).")
    parser.add_argument("folder", help="the wrapper's folder: the one that holds its sheet")
    parser.add_argument("--option", action="append", default=[], metavar="KEY=VALUE", help="an option of this body's own driver")
    parser.add_argument("--out", metavar="FILE", help="also write what was found to this file, as YAML")
    sub = parser.add_subparsers(dest="what", required=True)
    sub.add_parser("report", help="what answers")
    p = sub.add_parser("senses", help="each sense, told whenever it changes")
    p.add_argument("--seconds", type=float, default=30.0)
    p.add_argument("--only", nargs="*", default=None, metavar="SENSE")
    p = sub.add_parser("range", help="walk joints outward until Enter: their safe range")
    p.add_argument("joints", nargs="*", metavar="JOINT")
    p.add_argument("--channel", help="every joint of this channel, in turn")
    p.add_argument("--step", type=float, default=STEP_DEG)
    sub.add_parser("sounds", help="each sound, timed")
    p = sub.add_parser("soak", help="actions played for some minutes, its heat written down")
    p.add_argument("--minutes", type=float, default=10.0)
    p.add_argument("actions", nargs="+", metavar="ACTION")
    args = parser.parse_args(argv)

    given = dict(options or {})
    for pair in args.option:
        key, eq, value = pair.partition("=")
        if not eq or not key:
            parser.error(f"an option is KEY=VALUE, and '{pair}' is not")
        given[key] = value

    found: dict[str, Any] = {}
    bench = Bench(args.folder, given, clock)
    print(f"THE BENCH, {args.what}: {bench.sheet.name}  (DRAFT)")
    with bench:
        if args.what == "report":
            found = bench.report()
            for line in report_lines(found):
                print(line)
        elif args.what == "senses":
            print("Tip it, pat it, clap beside it. Each reading is told when it changes.")
            bench.senses(args.seconds, args.only)
        elif args.what == "range":
            joints = list(args.joints)
            if args.channel:
                joints += [j.id for j in bench.sheet.joints if j.channel == args.channel and j.id not in joints]
            if not joints:
                parser.error("name a joint, or a --channel")
            print("Hold it in the air or set it on a stand, the joint free to turn. Each joint walks outward from")
            print("its rest, toward one end and then the other. PRESS ENTER the moment it should go no further.")
            for id in joints:
                got = bench.range(id, _enter_pressed, step=args.step)
                found[id] = got
                print(f"  {id}: min: {got['min']:g}, max: {got['max']:g}   (stopped at {got['stopped_at']})")
            print("These are for its sheet. A joint nobody stopped has only the range the sheet already gave it.")
        elif args.what == "sounds":
            found = bench.sounds()
            for name, v in found.items():
                print(f"  {name}: {v['ms']} ms (its sheet says {v['sheet_ms']})")
        elif args.what == "soak":
            log = bench.soak(args.actions, args.minutes)
            found = {"soak": log}
            for row in log:
                print(f"  {row['at_s']:>7.1f} s  {row['action']:<16} heat {_said(row['heat_c'], ' C')}  cell {_said(row['cell_v'], ' V')}")
            heats = [row["heat_c"] for row in log if row["heat_c"] is not None]
            if len(heats) >= 2:
                print(f"its heat went from {heats[0]} to {heats[-1]} C, and was highest at {max(heats)} C")
    if args.out:
        Path(args.out).write_text(yaml.safe_dump({args.what: found}, sort_keys=False), encoding="utf-8")
        print(f"written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
