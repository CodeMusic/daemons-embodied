# wrappers/pidog -- the first body

*DRAFT: every word here waits on the user's approval. The design is the book's Part 12, "The first body: the PiDog".*

SunFounder's PiDog, the first kit, with the Raspberry Pi Zero 2 W that is in it. **It has not met the dog yet.** It
was written against SunFounder's own library source (its `pidog` package, and robot_hat 2.0 and 2.5.x, read
2026-11-30) and proved on a stand-in for that library, so everything here runs on any computer. Only the dog on the
bench proves it (B-12), and until then its ranges are not measured.

| File | What it is |
|---|---|
| `sheet.yaml` | twelve joints on three channels, seven senses (the seventh its processor's heat), a voice, eleven lights, its postures, its reflexes (lifted it flies, wags and whoops, set down it stands, patted it nods and wags, risen after a fall it stands) and its frame: the library's leg model as links, so its head has a glance, a sway and a breath |
| `actions/` | the 48 actions it comes with (B-14): SunFounder's, the user's own from RoverByteOS, and three that ask, under one set of names; and FLY, RoverByteOS's pose for when it is lifted (B-15) |
| `driver.py` | the eleven calls, through the library: its own motion loop, its own timing, its own stop |
| `standin.py` | a stand-in for the library, and the WORLD a hand makes for it (tip it, pat it, a sound from one side) |
| `test_pidog.py` | each of the library's traps, proved covered on the stand-in |

    python3 -m tools.bodycheck wrappers/pidog --option standin=true            # on any computer, dry
    python3 -m tools.bodycheck wrappers/pidog                                  # on the dog, servo power off
    python3 -m tools.bodycheck wrappers/pidog --live                           # on the dog, on the floor

On the dog the check takes several minutes each way: it plays every action from every posture it may start in, and
most of its 49 start from any of seven postures.

## Getting the dog ready

What the wrapper needs of the dog's Raspberry Pi, from SunFounder's own pages (read 2026-11-30). Nothing here names
a network, a user or a key: those are the dog's own, set when its card is made, and never written in this repository.

1. **Keep its calibration first.** The library keeps this dog's servo offsets (up to 20 degrees a joint) and its
   balance sensor's offsets in `~/.config/pidog/pidog.conf` on the card (the library's source names the file;
   SunFounder's pages do not). A new card has none, and the dog would be calibrated again. Copy that file off
   before anything is reflashed, and back onto the new card afterwards.
2. **A card moved from a Pi 4B may simply boot on a Zero 2 W.** One 64-bit Raspberry Pi OS image runs on both.
   Try the old card before making a new one.
3. **A new card**: Raspberry Pi Imager, the board the Zero 2 W, and **Raspberry Pi OS (64-bit)**; SunFounder says
   never the 32-bit one, and the driver refuses it. Lite is enough. A Zero 2 W is set up headless, so fill in the
   Imager's settings (its name, its user, its Wi-Fi, SSH on with your key) before writing the card.
4. **SunFounder's libraries**, as their install page gives them: `git`, `python3-pip`, `python3-setuptools` and
   `python3-smbus` from apt; robot-hat from its `2.5.x` branch (`sudo python3 install.py`); vilib
   (`sudo python3 install.py`); pidog (`sudo pip3 install . --break-system-packages`); then robot-hat's
   `sudo bash i2samp.sh` for the speaker, answering y three times, and a restart. I2C and SPI must be on
   (`sudo i2cdetect -y 1` shows the balance sensor at 0x36 and the lights at 0x74).
5. **This repository on the dog** (it is public, so a plain `git clone` over https) and its `requirements.txt`. For
   the bench, the clone is enough. To have the body program start with the dog, from a computer:
   `tools/install.sh <user>@<the dog> pidog` (B-37).
6. **Then the check, dry, with the servos' power off**: `python3 -m tools.bodycheck wrappers/pidog`. SunFounder runs
   everything with `sudo`; if the pins refuse an ordinary user, so does this.

## On the bench (B-12)

`tools/bench.py` is what the bench is done with. Each line is a few minutes with the dog on the desk:

    python3 -m tools.bench wrappers/pidog report                  # what answers: every part, every sense read once
    python3 -m tools.bench wrappers/pidog senses --seconds 60     # tip it, pat it, clap beside it: which way each reads
    python3 -m tools.bench wrappers/pidog range --channel legs    # each leg joint walked outward until you press Enter
    python3 -m tools.bench wrappers/pidog sounds                  # how long each of its sounds really lasts
    python3 -m tools.bench wrappers/pidog soak --minutes 10 SIT STAND WAG   # its heat under the fur, action after action

`range` is the first bench job: hold the dog in the air or on a stand, legs free, and press Enter the moment a
joint should go no further. It halts, keeps a margin of 5 degrees inside where you stopped it, and prints the
`min` and `max` for the sheet. `senses` settles what only the dog can tell: which way its balance leans, which pad
is front, which way its sound bearing counts, how hard a lift really pushes (`up_g`). `--out bench.yaml` keeps what
was found. Add `--option standin=true` to try any of it on a computer with no dog.

## A walk takes its steps

FORWARD, BACKWARD, TURN_LEFT, TURN_RIGHT and TROT each take `steps`, 1 to 5 and one unless said: `{forward 3}` walks
three strides and stands up once, at the end. The driver plays the library's own stride that many times; the motion
engine waits until the legs are still, however long that is. DRAFT: the gate asks for 0.30 m of room ahead whatever
the steps, and nothing yet halts a walk when something comes near part way.

## The day it performs a typed line

Phase C is done when the real dog passes the check live and performs a typed line. With its ranges in the sheet
and the check passed, the body program is started as itself and a line is typed at its door:

    python3 -m tools.bodyd wrappers/pidog --state ~/.config/daemons-body
    curl -s localhost:4780/body/say -d '{"line": "Hello. {sit} I am sitting {wag tail} now.", "by": "person"}'
    curl -s localhost:4780/body/do -d '{"name": "cell", "by": "person"}'       # an action that asks: its reading comes back
    curl -s -X POST localhost:4780/body/stop                   # the reflex: it lies down

It starts settled, says which words it said, which actions ran and which names it dropped, and does not walk until
ROAM is on. All of this was run on the stand-in on 2026-12-01 (`--option standin=true`), with those answers; the
voice is not built yet, so its words are counted and not heard.

The camera is reached through `picamera2` and the microphone through PyAudio. vilib's and robot-hat's installs are
expected to bring both (robot-hat brings PyAudio in as it starts); the bench will say.

## Its angles are the library's

The sheet's joints are the library's own servo angles, so that SunFounder's numbers and RoverByteOS's read the same
here: legs as `legs_move` takes them (left front, right front, left hind, right hind, upper then lower; the right
side mirrors the left), the head as `head_move_raw` takes it (before the 45 degrees the library adds to its pitch),
the tail as `tail_move` takes it.

## How it covers the library's traps

| Trap (Part 12, and its source) | Covered by |
|---|---|
| its action table looks a name up through `eval` | routines read by attribute, for keys of the driver's own closed table |
| `stop_and_lie()` runs at the wrong speed | never called: STOP and settling are the driver's own |
| "wait until done" returns a pose early | never called: the driver times everything by its own clock |
| `speak()` kills the sound server with sudo | never called: sound is played and cut through the library's mixer |
| touch and the sound bearing are polled | a thread of the driver's own, twenty times a second |
| the library never checks the cell | the same thread reads it once a second, and the processor's heat |
| a dying process keeps its pins | said plainly when the library cannot start; close() ends every library thread |
| `close()` leaves an alarm set | never called |
| a 64-bit system | refused otherwise, before the library is brought in |
| the per-dog calibration file | applied by the library as it writes; the driver neither reads nor writes it |

The stand-in raises on every one of those calls, so each test and each check run on it proves none was reached.

## What reading the library's source found (2026-11-30)

- **Its backward walk asks each upper leg for up to 112 degrees**, past the servo's half turn, for two or three
  frames. The servo has always stopped it at 90. The driver fits BACKWARD into the range (`fit=True` in ROUTINES)
  and refuses any other routine that leaves it: the user's choice (2026-11-30).
- **RoverByteOS's BOTTLE_FLIP sends its hind legs to 100 and -100**: the servo stopped those at 90 too, and 90 is
  what its action file says.
- **Its ultrasonic sensor answers in centimetres**, -1 with no echo and -2 when a reading goes wrong.
- **Importing the library needs `readchar`**, which its trot brings in at the top of the file.
- **Its sound's player keeps no handle**, so the library itself can never stop a sound once begun; the mixer can.
- **SunFounder's head actions are shifted by the posture** (its `pitch_comp`): the same nod is written for a dog
  sitting and for one standing. Here each head action's angles are fixed, as the library's defaults give them.
