# wrappers/pidog -- the first body

*DRAFT: every word here waits on the user's approval. The design is the book's Part 12, "The first body: the PiDog".*

SunFounder's PiDog, the first kit, with the Raspberry Pi Zero 2 W that is in it. **It has not met the dog yet.** It
was written against SunFounder's own library source (its `pidog` package and robot_hat 2.0, read 2026-11-30) and
proved on a stand-in for that library, so everything here runs on any computer. Only the dog on the bench proves it
(B-12), and until then its ranges are not measured.

| File | What it is |
|---|---|
| `sheet.yaml` | twelve joints on three channels, six senses, a voice, eleven lights, its postures |
| `actions/` | the 48 actions it comes with (B-14): SunFounder's, the user's own from RoverByteOS, and three that ask, under one set of names |
| `driver.py` | the ten calls, through the library: its own motion loop, its own timing, its own stop |
| `standin.py` | a stand-in for the library, and the WORLD a hand makes for it (tip it, pat it, a sound from one side) |
| `test_pidog.py` | each of the library's traps, proved covered on the stand-in |

    python3 -m tools.bodycheck wrappers/pidog --option standin=true            # on any computer, dry
    python3 -m tools.bodycheck wrappers/pidog                                  # on the dog, servo power off
    python3 -m tools.bodycheck wrappers/pidog --live                           # on the dog, on the floor

On the dog the check takes several minutes each way: it plays every action from every posture it may start in, and
most of its 48 start from any of six.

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
