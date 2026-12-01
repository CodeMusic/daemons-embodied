"""A stand-in for SunFounder's PiDog library, so the driver can be run on a computer that has no dog.

It is NOT the library. It offers only what the driver reaches, under the same names, and behaves as the library's
own source does where the driver depends on it (that source read 2026-11-30, and written again here in this
repository's own words, not copied):

- `Pidog()` starts with its legs at the library's LIE angles, its head and tail at 0.
- `legs`, `head` and `tail` each take `servo_write_all(angles)`, and keep every write, so a test can see what the
  servos were sent. The head's pitch arrives with the library's offset of 45 degrees already added.
- `actions_dict` answers `stand`, `forward`, `backward`, `turn_left`, `turn_right` and `trot` by attribute, each a
  `(frames, part)` pair. The walk and the trot are worked out the way the library's own `walk.py` and `trot.py`
  describe them (read 2026-11-30), with the published leg lengths, so the frames and their number are the library's.
- `pitch`, `roll` and `gyroData` as its balance thread leaves them; `dual_touch.read()` answers N, L, R, LS or RS;
  `ears.isdetected()` and `ears.read()`; `read_distance()` in centimetres (-1 for no echo); `get_battery_voltage()`;
  `rgb_strip.set_mode(...)`; and `music.pygame.mixer`, which plays and stops nothing but keeps count.

What a person does to a dog with their hands is a WORLD of its own, as the simulated body's is: `tip`, `touch`,
`sound_from`, `hand` (something in front of it, in centimetres), `cell`, `lift` (in g) and `warm`. The driver never
calls them.

`camera()` and `microphone()` stand for the dog's camera and its microphone.
"""

from __future__ import annotations

import threading
from math import acos, atan2, cos, pi, sqrt
from typing import Any

LEG = 42  # mm, the upper leg, as the library publishes it
FOOT = 76  # mm, the lower leg
HEAD_PITCH_OFFSET = 45
LIE = [45, -45, -45, 45, 45, -45, -45, 45]

SOUND_LENGTHS_S = {
    "single_bark_1": 0.6,
    "single_bark_2": 0.6,
    "pant": 1.5,
    "howling": 3.0,
    "growl_1": 1.5,
    "snoring": 2.5,
    "woohoo": 1.2,
}


# ------------------------------------------------------------------------------------------- the legs' angles


def coord2polar(y: float, z: float) -> tuple[float, float]:
    """A foot at (y, z) from its hip, in mm, as two angles in degrees (the library's coord2polar)."""
    u = sqrt(y * y + z * z)
    beta = acos(min(max((FOOT**2 + LEG**2 - u**2) / (2 * FOOT * LEG), -1), 1))
    angle1 = atan2(y, z)
    angle2 = acos(min(max((LEG**2 + u**2 - FOOT**2) / (2 * LEG * u), -1), 1))
    return (angle2 + angle1) / pi * 180, beta / pi * 180


def legs_angle_calculation(coords: list[list[float]]) -> list[float]:
    """Four feet into eight servo angles; the right side's are mirrored."""
    out: list[float] = []
    for i, (y, z) in enumerate(coords):
        leg_angle, foot_angle = coord2polar(y, z)
        foot_angle -= 90
        if i % 2 != 0:
            leg_angle, foot_angle = -leg_angle, -foot_angle
        out += [leg_angle, foot_angle]
    return out


class Walk:
    FORWARD, BACKWARD = 1, -1
    LEFT, STRAIGHT, RIGHT = -1, 0, 1
    SECTION_COUNT = 8
    STEP_COUNT = 6
    LEG_ORDER = [1, 0, 4, 0, 2, 0, 3, 0]
    LEG_STEP_HEIGHT = 20
    LEG_STEP_WIDTH = 80
    CENTER_OF_GRAVITY = -15
    LEG_POSITION_OFFSETS = [-10, -10, 20, 20]
    Z_ORIGIN = 80
    TURNING_RATE = 0.3
    LEG_ORIGINAL_Y_TABLE = [0, 2, 3, 1]

    def __init__(self, fb: int, lr: int):
        self.fb, self.lr = fb, lr
        t = self.TURNING_RATE
        scales = [[t, 1, t, 1], [1, 1, 1, 1], [1, t, 1, t]][lr + 1]
        y_offset = self.CENTER_OF_GRAVITY
        self.width = [self.LEG_STEP_WIDTH * scales[i] for i in range(4)]
        self.section = [self.width[i] / (self.SECTION_COUNT - 1) for i in range(4)]
        self.down = [self.section[i] / self.STEP_COUNT for i in range(4)]
        self.origin = [self.width[i] / 2 + y_offset + self.LEG_POSITION_OFFSETS[i] * scales[i] for i in range(4)]

    def _y(self, leg: int, step: int) -> float:
        theta = step * pi / (self.STEP_COUNT - 1)
        return self.origin[leg] + self.width[leg] * (cos(theta) - self.fb) / 2 * self.fb

    def _z(self, step: int) -> float:
        return self.Z_ORIGIN - self.LEG_STEP_HEIGHT * step / (self.STEP_COUNT - 1)

    def get_coords(self) -> list[list[list[float]]]:
        start = [[self.origin[i] - self.LEG_ORIGINAL_Y_TABLE[i] * 2 * self.section[i], self.Z_ORIGIN] for i in range(4)]
        coord = list(start)
        coords = []
        for section in range(self.SECTION_COUNT):
            for step in range(self.STEP_COUNT):
                raise_leg = self.LEG_ORDER[section if self.fb == 1 else self.SECTION_COUNT - section - 1]
                for i in range(4):
                    if raise_leg != 0 and i == raise_leg - 1:
                        coord[i] = [self._y(i, step), self._z(step)]
                    else:
                        coord[i] = [coord[i][0] + self.down[i] * self.fb, self.Z_ORIGIN]
                coords.append(list(coord))
        coords.append(start)
        return coords


class Trot:
    FORWARD, BACKWARD = 1, -1
    LEFT, STRAIGHT, RIGHT = -1, 0, 1
    SECTION_COUNT = 2
    STEP_COUNT = 3
    LEG_RAISE_ORDER = [[1, 4], [2, 3]]
    LEG_STEP_HEIGHT = 20
    LEG_STEP_WIDTH = 100
    CENTER_OF_GRAVITY = -17
    LEG_STAND_OFFSET = 5
    Z_ORIGIN = 80
    TURNING_RATE = 0.5
    LEG_STAND_OFFSET_DIRS = [-1, -1, 1, 1]
    LEG_ORIGINAL_Y_TABLE = [0, 1, 1, 0]

    def __init__(self, fb: int, lr: int):
        self.fb, self.lr = fb, lr
        t = self.TURNING_RATE
        scales = [[t, 1, t, 1], [1, 1, 1, 1], [1, t, 1, t]][lr + 1]
        if fb == self.FORWARD:
            y_offset = self.CENTER_OF_GRAVITY + (0 if lr == self.STRAIGHT else -2)
        elif fb == self.BACKWARD:
            y_offset = self.CENTER_OF_GRAVITY + (8 if lr == self.STRAIGHT else 1)
        else:
            y_offset = self.CENTER_OF_GRAVITY
        self.width = [self.LEG_STEP_WIDTH * scales[i] for i in range(4)]
        self.section = [self.width[i] / (self.SECTION_COUNT - 1) for i in range(4)]
        self.down = [self.section[i] / self.STEP_COUNT for i in range(4)]
        offset = [self.LEG_STAND_OFFSET * self.LEG_STAND_OFFSET_DIRS[i] for i in range(4)]
        self.origin = [self.width[i] / 2 + y_offset + offset[i] * scales[i] for i in range(4)]

    def _y(self, leg: int, step: int) -> float:
        theta = step * pi / (self.STEP_COUNT - 1)
        return self.origin[leg] + self.width[leg] * (cos(theta) - self.fb) / 2 * self.fb

    def _z(self, step: int) -> float:
        return self.Z_ORIGIN - self.LEG_STEP_HEIGHT * step / (self.STEP_COUNT - 1)

    def get_coords(self) -> list[list[list[float]]]:
        last = [[self.origin[i] - self.LEG_ORIGINAL_Y_TABLE[i] * self.section[i], self.Z_ORIGIN] for i in range(4)]
        coords = []
        for section in range(self.SECTION_COUNT):
            for step in range(self.STEP_COUNT):
                raise_legs = self.LEG_RAISE_ORDER[section if self.fb == 1 else self.SECTION_COUNT - section - 1]
                coord = []
                for i in range(4):
                    if i + 1 in raise_legs:
                        coord.append([self._y(i, step), self._z(step)])
                    else:
                        coord.append([last[i][0] + self.down[i] * self.fb, self.Z_ORIGIN])
                last = coord
                coords.append(coord)
        return coords


class ActionDict:
    """The routines the driver reads, by attribute. (The library's own looks a name up through eval; this one,
    like the driver, never does.)"""

    barycenter = -15

    @property
    def stand(self):
        x, y = self.barycenter, 95
        return [legs_angle_calculation([[x, y], [x, y], [x + 20, y - 5], [x + 20, y - 5]])], "legs"

    @property
    def forward(self):
        return [legs_angle_calculation(c) for c in Walk(Walk.FORWARD, Walk.STRAIGHT).get_coords()], "legs"

    @property
    def backward(self):
        return [legs_angle_calculation(c) for c in Walk(Walk.BACKWARD, Walk.STRAIGHT).get_coords()], "legs"

    @property
    def turn_left(self):
        return [legs_angle_calculation(c) for c in Walk(Walk.FORWARD, Walk.LEFT).get_coords()], "legs"

    @property
    def turn_right(self):
        return [legs_angle_calculation(c) for c in Walk(Walk.FORWARD, Walk.RIGHT).get_coords()], "legs"

    @property
    def trot(self):
        return [legs_angle_calculation(c) for c in Trot(Trot.FORWARD, Trot.STRAIGHT).get_coords()], "legs"


# ------------------------------------------------------------------------------------------------ its parts


class Servos:
    def __init__(self, count: int):
        self.count = count
        self.written: list[list[float]] = []
        self._lock = threading.Lock()

    def servo_write_all(self, angles: list[float]) -> None:
        if len(angles) != self.count:
            raise ValueError(f"{self.count} servos, {len(angles)} angles")
        with self._lock:
            self.written.append([float(a) for a in angles])

    def last(self) -> list[float] | None:
        with self._lock:
            return list(self.written[-1]) if self.written else None


class DualTouch:
    def __init__(self) -> None:
        self.now = "N"
        self.closed = False

    def read(self) -> str:
        return self.now

    def close(self) -> None:
        self.closed = True


class Ears:
    def __init__(self) -> None:
        self.bearing = -1
        self.closed = False

    def isdetected(self) -> bool:
        return self.bearing >= 0

    def read(self) -> int:
        deg, self.bearing = self.bearing, -1  # the library resets its busy line on every read
        return deg

    def close(self) -> None:
        self.closed = True


class RGBStrip:
    STYLES = ("monochromatic", "breath", "boom", "bark", "speak", "listen")

    def __init__(self) -> None:
        self.mode: tuple | None = ("breath", "black", 1, 1)
        self.closed = False

    def set_mode(self, style: str = "breath", color: Any = "white", bps: float = 1, brightness: float = 1) -> None:
        if style not in self.STYLES:
            raise ValueError(f"no such style {style}")
        self.mode = (style, color, bps, brightness)

    def close(self) -> None:
        self.mode = None
        self.closed = True


class _Sound:
    def __init__(self, mixer: "Mixer", length_s: float):
        self._mixer, self._length = mixer, length_s
        self.volume = 1.0

    def get_length(self) -> float:
        return self._length

    def set_volume(self, v: float) -> None:
        self.volume = v

    def play(self) -> None:
        self._mixer.played += 1


class Mixer:
    def __init__(self) -> None:
        self.played = 0
        self.stopped = 0

    def stop(self) -> None:
        self.stopped += 1

    def Sound(self, file: Any = None, **kw: Any) -> _Sound:  # noqa: N802 (the library's own spelling)
        if isinstance(file, str):
            name = file.rsplit("/", 1)[-1].rsplit(".", 1)[0]
            if name not in SOUND_LENGTHS_S:
                raise FileNotFoundError(file)
            return _Sound(self, SOUND_LENGTHS_S[name])
        data = file.read() if hasattr(file, "read") else b""
        return _Sound(self, max(0.0, (len(data) - 44) / 2 / 16000))


class _Pygame:
    def __init__(self) -> None:
        self.mixer = Mixer()


class Music:
    def __init__(self) -> None:
        self.pygame = _Pygame()


class Trap(AssertionError):
    """The driver reached a call of the library's that the wrapper is written never to reach."""


def _trap(name: str, why: str):
    def called(self: Any, *args: Any, **kwargs: Any) -> None:
        raise Trap(f"the driver called the library's {name}(): {why}")

    called.__name__ = name
    return called


class Pidog:
    SOUND_DIR = "standin/sounds/"

    # The library's calls this driver must never make, each with the reason (the design book, Part 12). The stand-in
    # raises on every one, so a test or a body check that runs on it proves they were never reached.
    speak = _trap("speak", "it kills the sound server with sudo on every call")
    speak_block = _trap("speak_block", "it kills the sound server with sudo on every call")
    stop_and_lie = _trap("stop_and_lie", "its speed goes into the wrong argument")
    close = _trap("close", "it lies down at the wrong speed and leaves an alarm set")
    do_action = _trap("do_action", "its action table looks a name up through eval")
    legs_move = _trap("legs_move", "the driver moves the servos itself, by its own clock")
    head_move = _trap("head_move", "the driver moves the servos itself, by its own clock")
    head_move_raw = _trap("head_move_raw", "the driver moves the servos itself, by its own clock")
    tail_move = _trap("tail_move", "the driver moves the servos itself, by its own clock")
    body_stop = _trap("body_stop", "it waits for the servos, and stop() waits for nothing")
    wait_all_done = _trap("wait_all_done", "it returns a pose early")
    wait_legs_done = _trap("wait_legs_done", "it returns a pose early")
    wait_head_done = _trap("wait_head_done", "it returns a pose early")
    wait_tail_done = _trap("wait_tail_done", "it returns a pose early")
    set_leg_offsets = _trap("set_leg_offsets", "the per-dog calibration file is read, never written")
    set_head_offsets = _trap("set_head_offsets", "the per-dog calibration file is read, never written")
    set_tail_offset = _trap("set_tail_offset", "the per-dog calibration file is read, never written")

    def __init__(self) -> None:
        self.legs, self.head, self.tail = Servos(8), Servos(3), Servos(1)
        self.leg_current_angles = list(LIE)
        self.head_current_angles = [0, 0, HEAD_PITCH_OFFSET]
        self.tail_current_angles = [0]
        self.actions_dict = ActionDict()
        self.imu = object()
        self.pitch = 0.0
        self.roll = 0.0
        self.accData = [-16384, 0, 0]
        self.gyroData = [0, 0, 0]
        self.dual_touch = DualTouch()
        self.ears = Ears()
        self.rgb_strip = RGBStrip()
        self.music = Music()
        self.distance_cm = 120.0
        self.battery_v = 7.9
        self.processor_c = 48.0  # not the library's: the Raspberry Pi's own reading, which the driver takes
        self.exit_flag = False

    def read_distance(self) -> float:
        return round(self.distance_cm, 2)

    def get_battery_voltage(self) -> float:
        return round(self.battery_v, 2)

    # --- the world: what a hand does to a dog. The driver never calls these.

    def tip(self, roll: float = 0.0, pitch: float = 0.0) -> None:
        self.roll, self.pitch = float(roll), float(pitch)

    def touch(self, code: str) -> None:
        if code not in ("N", "L", "R", "LS", "RS"):
            raise ValueError("a touch is N, L, R, LS or RS")
        self.dual_touch.now = code

    def sound_from(self, deg: int | None) -> None:
        self.ears.bearing = -1 if deg is None else int(deg) % 360

    def hand(self, cm: float | None) -> None:
        self.distance_cm = -1.0 if cm is None else float(cm)

    def cell(self, v: float) -> None:
        self.battery_v = float(v)

    def lift(self, g: float = 1.0) -> None:
        """Pressed down this hard, in g: 1 at rest, more while it is lifted or set down, less while it is carried."""
        self.accData = [-float(g) * 16384.0, 0.0, 0.0]

    def warm(self, c: float) -> None:
        self.processor_c = float(c)


class _Camera:
    def read(self) -> bytes:
        return b"\xff\xd8\xff\xe0standin\xff\xd9"  # a JPEG's first and last marks, and nothing between

    def close(self) -> None:
        pass


class _Microphone:
    def __init__(self) -> None:
        self.closed = False

    def read(self) -> bytes:
        return b"\x00\x00" * 160  # ten milliseconds of silence at 16000 a second

    def close(self) -> None:
        self.closed = True


def heat(dog: Pidog) -> float:
    """The processor's heat, as the Raspberry Pi reads it."""
    return dog.processor_c


def camera() -> _Camera:
    return _Camera()


def microphone() -> _Microphone:
    return _Microphone()
