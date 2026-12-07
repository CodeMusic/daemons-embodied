"""The PiDog's driver: SunFounder's PiDog, the first body (the design book, Part 12).

Its maker's library is brought in inside connect(), so the sheet reads and the tests run on a computer that has
none. With the option `standin` it is given `standin.py` instead, a stand-in for the library kept in this folder,
and the whole driver runs on any computer: that is how the tests and a dry body check reach it before the dog does.

**It moves the servos itself.** One thread of its own, the motion loop, works out where each joint should be on the
path it was sent along and writes each channel's servos through the library's `servo_write_all`, fifty times a
second, only when they changed. The library's own action buffers, its waits and its stop_and_lie() are never used,
so everything is timed by this driver's clock and stopped by this driver alone.

How it covers the traps the book lists (Part 12), and what reading the library's source added (2026-11-30):

- **The library's action table looks a name up through eval.** Nothing here passes it a name: each of the maker's
  routines is read from that table by attribute, for a key of ROUTINES, this driver's own closed table.
- **stop_and_lie() passes its speed into the wrong argument**, and **close() sets an alarm it never clears.**
  Neither is called. close() settles the dog by the motion loop and ends the library's threads itself.
- **"Wait until done" returns a pose early.** Nothing waits on the library: `status().moving` is this driver's.
- **speak() kills the sound server, with sudo, on every call.** The driver plays the library's sound files and its
  own samples through the mixer the library opened, and cuts every one of them with the mixer's stop().
- **Touch and the sound bearing are polled, not pushed.** A second thread of its own polls both twenty times a
  second, and reads the cell and the processor's heat once a second, since the library never checks the cell.
- **A process that dies keeps the pins claimed.** connect() says so when the library cannot start for it, and
  close() lets every thread of the library's go. Restarting the body cleanly is the service's work (B-10).
- **It needs a 64-bit system.** connect() refuses any other, before the library is brought in.
- **Calibration is a per-dog file.** The library applies its offsets as it writes; this driver reads none of it and
  writes none of it.

Its joints are the library's own servo angles: legs as `legs_move` takes them, the right side mirroring the left;
the head as `head_move_raw` takes it, before the library's 45 degrees are added to the pitch (the driver adds them);
the tail as `tail_move` takes it.

Options, all its own: `clock` (time handed in), `standin` (true: the stand-in, not the library), `volume` (0 to 100).
"""

from __future__ import annotations

import io
import math
import platform
import sys
import threading
import time
import wave
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping

from embodied.clock import Clock
from embodied.driver import BaseDriver, Manner, Sound, Status
from embodied.sheet import Refused, Sheet

# The library's order of each channel's servos.
LEGS = ("lf_upper", "lf_lower", "rf_upper", "rf_lower", "lh_upper", "lh_lower", "rh_upper", "rh_lower")
HEAD = ("head_yaw", "head_roll", "head_pitch")
TAIL = ("tail",)
HEAD_PITCH_OFFSET = 45.0  # the library adds this to the head's pitch on its way to the servo


@dataclass(frozen=True)
class Gait:
    """One of the library's own leg routines, read from its action table by this attribute, and played at the
    library's speed (0 to 100). It ends standing: the table's STAND is played after it."""

    attribute: str
    speed: int
    fit: bool = False  # sent only as far as the sheet's range, as the servo itself stops it (BACKWARD, below)


@dataclass(frozen=True)
class Noise:
    """One of the library's own sound files, by its file's name in the library's sounds folder."""

    file: str


# The maker's own routines this body may run: the only keys run() takes, and the only attributes ever read.
#
# BACKWARD is fitted. The library's backward walk, as its own walk.py works it out, sends each upper leg past the
# servo's half turn for two or three frames (to 112 degrees, 2026-11-30); the servo has always stopped it at 90.
# Every other routine is refused whole if a frame leaves the range. Fitting it is the user's choice (2026-11-30).
ROUTINES: dict[str, Gait | Noise] = {
    "forward": Gait("forward", 98),
    "backward": Gait("backward", 98, fit=True),
    "turn_left": Gait("turn_left", 98),
    "turn_right": Gait("turn_right", 98),
    "trot": Gait("trot", 98),
    "bark": Noise("single_bark_1.mp3"),
    "bark_harder": Noise("single_bark_2.mp3"),
    "pant": Noise("pant.mp3"),
    "howl": Noise("howling.mp3"),
    "growl": Noise("growl_1.mp3"),
    "snore": Noise("snoring.mp3"),
    "whoop": Noise("woohoo.mp3"),
}

MAX_STEPS = 5  # the most strides a gait is played for in one go; the sheet's `steps` says the same
TICK_S = 0.02  # the motion loop's beat
POLL_S = 0.05  # how often touch and the sound bearing are asked
SLOW_S = 1.0  # how often the cell and the heat are read
TOUCH_HOLD_S = 0.5  # a touch is reported this long after it was felt
BEARING_HOLD_S = 1.0  # a sound's bearing, this long after it was heard
SETTLE_DEG_S = 120.0  # it settles gently
CLOSE_WITHIN_S = 5.0  # close() waits this long, at most, for the dog to settle
BALANCE_WITHIN_S = 3.0  # connect() waits this long, at most, for the balance sensor's first reading
GYRO_LSB_PER_DPS = 16.4  # the balance sensor's scale, as the library sets it
ACC_LSB_PER_G = 16384.0  # and its accelerometer's: gravity lies along its x, as the library's own pitch and roll take it
HEAT_FILE = Path("/sys/class/thermal/thermal_zone0/temp")  # the processor's heat, in thousandths of a degree
TOUCHES = {"L": ("rear", None), "R": ("front", None), "LS": ("rear", "forward"), "RS": ("front", "back")}
LIGHTS = {"steady": "monochromatic", "breathe": "breath", "pulse": "boom"}
EAR_RATE_HZ = 16000


def library_frame_ms(delta_deg: float, speed: float, top_speed: float) -> int:
    """How long the library takes over one frame of a routine: 1000 - 9.9 x speed milliseconds, never faster than
    the joints' top speed, in steps of ten (robot_hat 2.0's servo_move, read 2026-11-30). A frame that moves
    nothing still takes one step."""
    if delta_deg <= 0:
        return 10
    total = max(1000.0 - 9.9 * max(0.0, min(100.0, float(speed))), delta_deg / top_speed * 1000.0)
    return max(10, math.ceil(total / 10.0 - 1e-9) * 10)


def _flag(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "no")
    return bool(value)


@dataclass(frozen=True)
class _Library:
    Pidog: Callable[[], Any]
    camera: Callable[[], Any]
    microphone: Callable[[], Any]
    heat: Callable[[Any], float | None]  # the processor's heat, in degrees, given the dog


class Driver(BaseDriver):
    hardware = True
    natives = frozenset(ROUTINES)

    def __init__(self, sheet: Sheet, clock: Clock | None = None, standin: Any = False, volume: Any = 80):
        super().__init__(sheet)
        self._clock = clock or Clock()
        self._standin = _flag(standin)
        loud = float(volume)
        if not 0.0 <= loud <= 100.0:
            raise ValueError("its volume is 0 to 100")
        self._volume = loud / 100.0

        self._lock = threading.RLock()  # held by every call but stop(), through _held
        self._stops: deque[float] = deque()  # the moments stop() was asked for and not yet applied
        self._wake = threading.Event()  # stop() wakes the motion loop at once
        self._ending = threading.Event()

        # Rule 2, the driver's own copy of every joint's range. It does not use the body program's check.
        self._range = {j.id: (float(j.min), float(j.max)) for j in sheet.joints}
        missing = [id for id in LEGS + HEAD + TAIL if id not in self._range]
        if missing:
            raise ValueError(f"the sheet has no joint '{missing[0]}', and this driver moves it")
        self._speed = {j.id: float(j.top_speed) for j in sheet.joints}
        self._channel = {j.id: j.channel for j in sheet.joints}
        self._settled = {j.id: float(j.rest) for j in sheet.joints}
        self._settled.update(sheet.posture(sheet.settle).pose)

        now = self._clock.now()
        # Each joint's path: (time, angle) points it passes through. The library starts every servo at its rest.
        self._path: dict[str, list[tuple[float, float]]] = {j.id: [(now, float(j.rest))] for j in sheet.joints}
        self._dog: Any = None
        self._lib: _Library | None = None
        self._mixer: Any = None
        self._routines: dict[str, list[dict[str, float]]] = {}
        self._unusable: dict[str, str] = {}
        self._sound_until: float | None = None
        self._sent: dict[str, list[float]] = {}  # what each channel's servos were last written
        self._threads: list[threading.Thread] = []
        self._touch: tuple[str | None, str | None, float] = (None, None, -math.inf)
        self._bearing: tuple[float | None, float] = (None, -math.inf)
        self._cell_v: float | None = None
        self._heat_c: float | None = None
        self._eye: Any = None
        self._ear: Any = None
        self._parts: dict[str, bool] = {}

    # ------------------------------------------------------------------------------------- the eleven calls

    def connect(self) -> None:
        with self._held():
            if self._dog is not None:
                return
            lib = self._library()
            try:
                dog = lib.Pidog()
            except Exception as e:  # noqa: BLE001 (whatever the library raises, said plainly)
                raise RuntimeError(_why_it_did_not_start(e)) from e
            self._dog, self._lib = dog, lib
            self._mixer = _mixer_of(dog)
            self._read_routines(dog)
            now = self._clock.now()
            self._path = {id: [(now, a)] for id, a in self._where_it_started(dog).items()}
            self._sent = {}
            self._sound_until = None
            # Every part's line is here from the start: the senses' thread changes values, never the keys.
            self._parts = {
                "legs": True,
                "head": True,
                "tail": True,
                "touch": True,
                "ears": True,
                "cell": True,
                "speaker": self._mixer is not None,
                "lights": getattr(dog, "rgb_strip", None) is not None,
            }
            self._ending.clear()
        self._read_slowly()
        self._await_balance()
        self._threads = [
            threading.Thread(target=self._drive, name="body-motion", daemon=True),
            threading.Thread(target=self._watch, name="body-senses", daemon=True),
        ]
        for thread in self._threads:
            thread.start()

    def close(self) -> None:
        """Halt it, settle it by the motion loop, wait for it to arrive, then let the hardware go. The library's
        own close() is not used: it lies the dog down at the wrong speed and leaves an alarm set."""
        if self._dog is None:
            return
        self.stop()
        try:
            self.settle()
            waited = 0.0
            while self.status().moving and waited < CLOSE_WITHIN_S:
                self._clock.sleep(TICK_S)
                waited += TICK_S
            with self._held():
                if self._dog is not None:
                    self._write(self._clock.now())  # where it settled, written once more before the loop ends
        finally:
            self._ending.set()
            self._wake.set()
            for thread in self._threads:
                thread.join(1.0)
            self._threads = []
            with self._held():
                dog, self._dog = self._dog, None
                self._sound_until = None
                for part in (self._eye, self._ear):
                    _quietly(getattr(part, "close", None))
                self._eye = self._ear = None
                if dog is not None:
                    _quietly(getattr(self._mixer, "stop", None))
                    for name in ("rgb_strip", "dual_touch", "ears"):
                        _quietly(getattr(getattr(dog, name, None), "close", None))
                    try:
                        dog.exit_flag = True  # every thread of the library's ends on this
                    except Exception:  # noqa: BLE001
                        pass
                self._mixer = None

    def status(self) -> Status:
        with self._held():
            now = self._clock.now()
            pose = self._pose(now)
            v, percent = self._cell_now()
            return Status(
                cell_v=v,
                cell_percent=percent,
                heat_c=self._heat_c,
                upright=self._upright(),
                parts=dict(self._parts),
                moving=self._moving(now),
                pose=pose,
            )

    def stop(self) -> None:
        """Halt every channel now, and cut its sound. Safe from any thread at any moment, connected or not.

        It waits for nothing: it writes its moment down, wakes the motion loop and returns. Every call that holds
        the body applies what was written first (`_held`), as of that moment, and so does the motion loop, which
        writes the halted pose to the servos and stops the mixer within one beat."""
        self._stops.append(self._clock.now())  # one step, which no other thread can come between
        self._wake.set()

    def settle(self) -> None:
        with self._held():
            self._must_be_connected()
            now = self._clock.now()
            pose = self._pose(now)
            furthest = max((abs(a - pose[id]) for id, a in self._settled.items()), default=0.0)
            self._send(self._settled, max(0.4, furthest / SETTLE_DEG_S), now)

    def move(self, targets: Mapping[str, float], ms: int) -> None:
        self._refuse_outside_range(targets)
        if isinstance(ms, bool) or not isinstance(ms, int) or ms < 1:
            raise Refused("a move's time is a whole number of milliseconds")
        with self._held():
            self._must_be_connected()
            self._send(targets, ms / 1000.0, self._clock.now())

    def run(self, native: str, args: Mapping[str, float | str]) -> None:
        routine = ROUTINES.get(native) if isinstance(native, str) else None  # rule 1: looked up, never run by name
        if routine is None:
            raise Refused(f"'{native}' is not one of its routines")
        if isinstance(routine, Noise):
            if args:
                raise Refused(f"'{native}' takes no arguments")
            with self._held():
                self._must_be_connected()
                self._play_file(routine.file, self._clock.now())
            return
        steps = _steps(native, args)
        with self._held():
            self._must_be_connected()
            if native in self._unusable:
                raise Refused(self._unusable[native])
            self._lay(self._strides(native, steps), routine.speed, self._clock.now())

    def sense(self, name: str) -> Mapping[str, Any]:
        sense = self.sheet.sense(name) if isinstance(name, str) else None
        if sense is None:
            raise Refused(f"it has no sense '{name}'")
        with self._held():
            dog = self._must_be_connected()
            now = self._clock.now()
            kind = sense.kind
            if kind == "balance":
                roll, pitch = _number(getattr(dog, "roll", None)), _number(getattr(dog, "pitch", None))
                if getattr(dog, "imu", None) is None or roll is None or pitch is None:
                    raise RuntimeError("its balance sensor does not answer")
                gyro = getattr(dog, "gyroData", None) or [0.0]
                turn = _number(gyro[0]) or 0.0
                reading = {"roll_deg": round(roll, 2), "pitch_deg": round(pitch, 2), "turn_dps": round(turn / GYRO_LSB_PER_DPS, 2)}
                acc = getattr(dog, "accData", None)
                ax = _number(acc[0]) if isinstance(acc, (list, tuple)) and acc else None
                if ax is not None:
                    reading["up_g"] = round(-ax / ACC_LSB_PER_G, 3)  # 1 at rest, as the library's offsets leave it
                return reading
            if kind == "range":
                cm = _number(dog.read_distance())
                lo, hi = sense.params["min_m"], sense.params["max_m"]
                if cm is None or cm <= 0 or cm / 100.0 > hi:  # -1 is no echo, -2 a reading that went wrong
                    return {"m": None}
                return {"m": round(max(lo, cm / 100.0), 3)}
            if kind == "touch":
                pad, stroke, at = self._touch
                if now - at > TOUCH_HOLD_S:
                    return {"pad": None, "stroke": None}
                return {"pad": pad, "stroke": stroke}
            if kind == "sound_bearing":
                deg, at = self._bearing
                if deg is None or now - at > BEARING_HOLD_S:
                    return {"deg": None}
                step = sense.params["step_deg"]
                return {"deg": (round(deg / step) * step) % 360}
            if kind == "sight":
                if self._eye is None:
                    self._eye = self._lib.camera()  # the camera is opened the first time it is looked through
                return {"frame": bytes(self._eye.read()), "format": "jpeg"}
            if kind == "heat":
                c = _number(self._lib.heat(dog))
                if c is None:
                    raise RuntimeError("its processor's heat cannot be read")
                return {"c": round(c, 1)}
            if kind == "cell":
                v, percent = self._cell_now()
                if v is None:
                    raise RuntimeError("its cell does not answer")
                return {"v": v, "percent": percent}
        raise Refused(f"it cannot read a '{sense.kind}'")

    def play(self, sound: Sound) -> None:
        with self._held():
            self._must_be_connected()
            if self._mixer is None:
                raise RuntimeError("its speaker does not answer")
            noise = self._mixer.Sound(file=io.BytesIO(_wav(sound)))
            noise.set_volume(self._volume)
            noise.play()
            self._sound_until = self._clock.now() + sound.ms / 1000.0

    def hear(self) -> Sound | None:
        """What its microphone has heard since it was last asked. The microphone is opened the first time."""
        with self._held():
            self._must_be_connected()
            if self._ear is None:
                try:
                    self._ear = self._lib.microphone()
                    self._parts["microphone"] = True
                except Exception as e:  # noqa: BLE001
                    self._parts["microphone"] = False
                    raise RuntimeError(f"its microphone does not answer: {type(e).__name__}: {e}") from e
            pcm = bytes(self._ear.read())
        return Sound(pcm, EAR_RATE_HZ) if pcm else None

    def light(self, manner: Manner) -> None:
        with self._held():
            dog = self._must_be_connected()
            strip = getattr(dog, "rgb_strip", None)
            if strip is None:
                raise RuntimeError("its lights do not answer")
            if manner.rhythm == "dark":
                strip.set_mode("monochromatic", "black", 1, 1)
            else:
                strip.set_mode(LIGHTS[manner.rhythm], list(manner.colour), float(manner.tempo), 1)

    # command(raw) is not offered: everything this body has, the sheet can say.

    # ------------------------------------------------------------------------------------------- inside

    @contextmanager
    def _held(self) -> Iterator[None]:
        """Hold the body for one call. Every call but stop() does, and a stop that was asked for is applied
        before the call does anything else."""
        with self._lock:
            self._halt()
            yield

    def _halt(self) -> None:
        """With the body held: halt it as of the earliest moment stop() wrote down, and cut every sound."""
        if not self._stops:
            return
        at = min(self._stops.popleft() for _ in range(len(self._stops)))
        for id, path in self._path.items():
            self._path[id] = [(at, _at(path, at))]
        self._sound_until = None
        _quietly(getattr(self._mixer, "stop", None))

    def _library(self) -> _Library:
        if self._standin:
            from . import standin

            return _Library(standin.Pidog, standin.camera, standin.microphone, standin.heat)
        _must_be_64_bit()
        try:
            from pidog import Pidog
        except ImportError as e:
            raise RuntimeError(
                f"SunFounder's library is not on this computer ({e}). On the dog it is installed by its maker's own "
                "steps; it also needs the readchar package, which it brings in as it starts"
            ) from e
        return _Library(Pidog, _Eye, _Ear, _processor_heat)

    def _read_routines(self, dog: Any) -> None:
        """Read each gait from the library's action table, by attribute, and check it against this driver's own
        range table. A gait that leaves the range is kept out, and run() says why."""
        self._routines, self._unusable = {}, {}
        table = dog.actions_dict
        frames, part = getattr(table, "stand")
        stand = dict(zip(LEGS, (float(a) for a in frames[0])))
        for key, routine in ROUTINES.items():
            if not isinstance(routine, Gait):
                continue
            try:
                frames, part = getattr(table, routine.attribute)
                if part != "legs":
                    raise ValueError(f"it moves the {part}, and a gait moves the legs")
                poses = [dict(zip(LEGS, (float(a) for a in f))) for f in frames] + [stand]
                for pose in poses:
                    if len(pose) != len(LEGS):
                        raise ValueError("a frame without all eight legs' angles")
                    if routine.fit:
                        for id, angle in pose.items():
                            pose[id] = min(max(angle, self._range[id][0]), self._range[id][1])
                    self._refuse_outside_range(pose)
            except (Refused, ValueError, TypeError, AttributeError) as e:
                self._unusable[key] = f"the library's '{routine.attribute}' cannot be run: {e}"
                continue
            self._routines[key] = poses

    def _strides(self, key: str, steps: int) -> list[dict[str, float]]:
        """A gait's frames for this many strides, and then its stand: it stands up once, at the end."""
        frames = self._routines[key]
        return frames[:-1] * steps + frames[-1:]

    def routine_ms(self, key: str, start: Mapping[str, float], steps: int = 1) -> int:
        """How long a gait takes from this pose, as the motion loop plays it (for the sheet's `knows`)."""
        at = dict(start)
        total = 0
        for pose in self._strides(key, steps):
            delta = max(abs(pose[id] - at[id]) for id in pose)
            total += library_frame_ms(delta, ROUTINES[key].speed, min(self._speed[id] for id in pose))
            at.update(pose)
        return total

    def _where_it_started(self, dog: Any) -> dict[str, float]:
        """The library puts every servo at its own start as it begins; read it back where it says."""
        start = {j.id: float(j.rest) for j in self.sheet.joints}
        for ids, name, shift in ((LEGS, "leg_current_angles", (0.0,) * 8), (HEAD, "head_current_angles", (0.0, 0.0, HEAD_PITCH_OFFSET)), (TAIL, "tail_current_angles", (0.0,))):
            values = getattr(dog, name, None)
            if isinstance(values, (list, tuple)) and len(values) == len(ids):
                for id, value, off in zip(ids, values, shift):
                    n = _number(value)
                    if n is not None:
                        start[id] = n - off
        return start

    def _drive(self) -> None:
        """The motion loop: each beat, or at once when stop() wakes it, write where every joint should be now."""
        while not self._ending.is_set():
            self._wake.wait(TICK_S)
            self._wake.clear()
            try:
                with self._held():
                    if self._dog is None or self._ending.is_set():
                        return
                    self._write(self._clock.now())
            except Exception:  # noqa: BLE001 (a channel that did not take its write says so in status().parts)
                pass

    def _write(self, now: float) -> None:
        """With the body held: write each channel's servos where its joints should be now, if that changed."""
        pose = self._pose(now)
        dog = self._dog
        for channel, ids, servos in (("legs", LEGS, dog.legs), ("head", HEAD, dog.head), ("tail", TAIL, dog.tail)):
            angles = [round(pose[id], 2) for id in ids]
            if channel == "head":
                angles[2] = round(angles[2] + HEAD_PITCH_OFFSET, 2)
            if self._sent.get(channel) == angles:
                continue
            try:
                servos.servo_write_all(angles)
            except Exception:
                self._parts[channel] = False
                raise
            self._parts[channel] = True
            self._sent[channel] = angles

    def _watch(self) -> None:
        """The senses the library leaves to be polled: touch and the sound bearing, twenty times a second; the
        cell and the processor's heat, once a second."""
        slow_at = time.monotonic()
        while not self._ending.wait(POLL_S):
            dog = self._dog
            if dog is None:
                return
            now = self._clock.now()
            try:
                code = dog.dual_touch.read()
                if code in TOUCHES:
                    pad, stroke = TOUCHES[code]
                    self._touch = (pad, stroke, now)
                self._parts["touch"] = True
            except Exception:  # noqa: BLE001
                self._parts["touch"] = False
            try:
                if dog.ears.isdetected():
                    deg = _number(dog.ears.read())
                    if deg is not None and 0 <= deg < 360:  # -1 is no bearing
                        self._bearing = (deg, now)
                self._parts["ears"] = True
            except Exception:  # noqa: BLE001
                self._parts["ears"] = False
            if time.monotonic() - slow_at >= SLOW_S:
                slow_at = time.monotonic()
                self._read_slowly()

    def _await_balance(self) -> None:
        """The library's balance thread finds its own level before its first reading, ten samples a tenth of a
        second apart, and only then has a roll and a pitch. Wait for them, a little, in real time: a body whose
        balance never answers is told by sense() and status()."""
        dog = self._dog
        if dog is None or getattr(dog, "imu", None) is None:
            return
        until = time.monotonic() + BALANCE_WITHIN_S
        while time.monotonic() < until:
            if _number(getattr(dog, "roll", None)) is not None and _number(getattr(dog, "pitch", None)) is not None:
                return
            time.sleep(0.05)

    def _read_slowly(self) -> None:
        dog = self._dog
        if dog is None:
            return
        try:
            v = _number(dog.get_battery_voltage())
            self._cell_v = v if v is not None and v > 0 else None
            self._parts["cell"] = self._cell_v is not None
        except Exception:  # noqa: BLE001
            self._parts["cell"] = False
        try:
            c = _number(self._lib.heat(dog)) if self._lib is not None else None
            self._heat_c = round(c, 1) if c is not None else None
        except Exception:  # noqa: BLE001
            self._heat_c = None

    def _cell_now(self) -> tuple[float | None, float | None]:
        cell = self.sheet.sense_of("cell")
        v = self._cell_v
        if v is None or cell is None:
            return None, None
        p = cell.params
        return round(v, 2), round(max(0.0, min(100.0, (v - p["empty_v"]) / (p["full_v"] - p["empty_v"]) * 100.0)), 1)

    def _upright(self) -> bool | None:
        limit = self.sheet.limits.tilt_deg
        dog = self._dog
        if limit is None or dog is None or getattr(dog, "imu", None) is None:
            return None
        roll, pitch = _number(getattr(dog, "roll", None)), _number(getattr(dog, "pitch", None))
        if roll is None or pitch is None:
            return None
        c = math.cos(math.radians(roll)) * math.cos(math.radians(pitch))
        return math.degrees(math.acos(max(-1.0, min(1.0, c)))) <= limit

    def _play_file(self, file: str, now: float) -> None:
        if self._mixer is None:
            raise RuntimeError("its speaker does not answer")
        folder = getattr(self._dog, "SOUND_DIR", None)
        if not isinstance(folder, str) or not folder:
            raise RuntimeError("the library does not say where its sounds are")
        try:
            noise = self._mixer.Sound(str(Path(folder) / file))
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"its sound '{file}' could not be played: {type(e).__name__}: {e}") from e
        noise.set_volume(self._volume)
        noise.play()
        self._sound_until = now + float(noise.get_length())

    def _must_be_connected(self) -> Any:
        if self._dog is None:
            raise RuntimeError("the body is not connected")
        return self._dog

    def _refuse_outside_range(self, targets: Mapping[str, float]) -> None:
        """The second check (Part 4): the driver refuses a target outside the sheet's range by its own table."""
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

    def _send(self, targets: Mapping[str, float], seconds: float, now: float) -> None:
        for id, angle in targets.items():
            here = _at(self._path[id], now)
            # Never faster than the joint's top speed: asked to be, it arrives late.
            took = max(seconds, abs(angle - here) / self._speed[id])
            self._path[id] = [(now, here), (now + took, float(angle))]

    def _lay(self, poses: list[dict[str, float]], speed: int, now: float) -> None:
        """A routine's frames laid on the joints' paths, each taking what the library would take over it."""
        at = {id: _at(self._path[id], now) for id in poses[0]}
        for id in at:
            self._path[id] = [(now, at[id])]
        t = now
        for pose in poses:
            delta = max(abs(pose[id] - at[id]) for id in pose)
            t += library_frame_ms(delta, speed, min(self._speed[id] for id in pose)) / 1000.0
            for id, angle in pose.items():
                self._path[id].append((t, angle))
                at[id] = angle

    def _pose(self, now: float) -> dict[str, float]:
        return {id: _at(path, now) for id, path in self._path.items()}

    def _moving(self, now: float) -> frozenset[str]:
        channels = {self._channel[id] for id, path in self._path.items() if path[-1][0] > now}
        if self._sound_until is not None and self._sound_until > now:
            channels.add("voice")
        return frozenset(channels)


# ------------------------------------------------------------------------------------- the dog's own parts


class _Eye:
    """Its camera, through the Raspberry Pi's own camera library."""

    def __init__(self) -> None:
        from picamera2 import Picamera2

        self._camera = Picamera2()
        self._camera.configure(self._camera.create_still_configuration(main={"size": (640, 480)}))
        self._camera.start()

    def read(self) -> bytes:
        out = io.BytesIO()
        self._camera.capture_file(out, format="jpeg")
        return out.getvalue()

    def close(self) -> None:
        self._camera.stop()
        self._camera.close()


class _Ear:
    """Its microphone, through PyAudio, which the library's sound already brings: 16-bit samples, one channel."""

    def __init__(self) -> None:
        import pyaudio

        self._go_on = pyaudio.paContinue
        self._chunks: deque[bytes] = deque(maxlen=EAR_RATE_HZ * 10 // 1024)  # ten seconds at most
        self._audio = pyaudio.PyAudio()
        self._stream = self._audio.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=EAR_RATE_HZ,
            input=True,
            frames_per_buffer=1024,
            stream_callback=self._heard,
        )

    def _heard(self, data: bytes, frames: int, info: Any, status: Any) -> tuple[None, Any]:
        self._chunks.append(bytes(data))
        return None, self._go_on

    def read(self) -> bytes:
        out = []
        while self._chunks:
            out.append(self._chunks.popleft())
        return b"".join(out)

    def close(self) -> None:
        self._stream.stop_stream()
        self._stream.close()
        self._audio.terminate()


# ------------------------------------------------------------------------------------------------ helpers


def _steps(native: str, args: Mapping[str, float | str] | None) -> int:
    """How many strides a gait is asked for: `steps`, a whole number from 1 to MAX_STEPS, and one if it is not
    said. A gait takes nothing else."""
    args = dict(args or {})
    steps = args.pop("steps", 1)
    if args:
        raise Refused(f"'{native}' takes no '{sorted(args)[0]}'")
    if isinstance(steps, bool) or not isinstance(steps, (int, float)) or steps != int(steps) or not 1 <= steps <= MAX_STEPS:
        raise Refused(f"'{native}' takes 1 to {MAX_STEPS} steps")
    return int(steps)


def _processor_heat(dog: Any) -> float | None:
    """The Raspberry Pi's own reading of its processor's heat: under the fur, the nearest thing to the servos'."""
    try:
        return int(HEAT_FILE.read_text().strip()) / 1000.0 if HEAT_FILE.is_file() else None
    except (OSError, ValueError):
        return None


def _must_be_64_bit() -> None:
    machine = platform.machine().lower()
    if sys.maxsize <= 2**32 or machine not in ("aarch64", "arm64"):
        raise RuntimeError(
            f"SunFounder's library needs a 64-bit Raspberry Pi OS, and this is {machine or 'a system it cannot name'}"
        )


def _why_it_did_not_start(e: BaseException) -> str:
    said = f"the library did not start: {type(e).__name__}: {e}"
    if "busy" in str(e).lower():
        said += " (a pin is still claimed: a process of the body's that ended badly may hold it; restart the body)"
    return said


def _mixer_of(dog: Any) -> Any:
    try:
        return dog.music.pygame.mixer
    except AttributeError:
        return None


def _wav(sound: Sound) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sound.rate_hz)
        w.writeframes(bytes(sound.pcm))
    return out.getvalue()


def _number(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def _quietly(call: Callable[[], Any] | None) -> None:
    if call is None:
        return
    try:
        call()
    except Exception:  # noqa: BLE001 (letting go of a part that has already gone)
        pass


def _at(path: list[tuple[float, float]], now: float) -> float:
    """Where a joint is on its path at this moment."""
    if now <= path[0][0]:
        return path[0][1]
    for (t0, a0), (t1, a1) in zip(path, path[1:]):
        if now < t1:
            return a0 + (a1 - a0) * ((now - t0) / (t1 - t0)) if t1 > t0 else a1
    return path[-1][1]
