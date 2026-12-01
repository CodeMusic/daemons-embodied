# LAYOUT -- where each kind of code lives

*Kept true in the same commit as any folder change. The plan is the design book's Part 14; a folder marked
**to come** does not exist yet, and each is marked with its ticket when its first file lands.*

| Folder | What lives there | Since |
|---|---|---|
| `embodied/` | the body program: the one process that holds the hardware | B-2 (2026-11-25) |
| `embodied/sheet.py` | the sheet, read and checked: joints, senses by kind, voice, lights, postures, limits, lengths, the actions' records | B-2 |
| `embodied/driver.py` | the driver's ten calls (`BaseDriver`), and `Checked`, the body program's hold on a driver: every name and number checked against the sheet, and no `command` | B-2 |
| `embodied/wrapper.py` | loading a wrapper's folder: its sheet, then its `Driver` | B-2 |
| `embodied/clock.py` | time that can be handed in, so what is timed can be tested | B-2 |
| `embodied/program.py` | the body program's inside: a DO beat through the gate and on to the motion engine on a thread of its own, in the order the beats came; an action that asks reads its sense; STOP drops and settles; an answer spoken over lets a must-finish action complete and brings any other to rest. Its door is `psychic/door.py` (B-10) | B-11 (2026-11-30) |
| `embodied/brainstem/` | the fall reflex (`fall.py`): tilt past the sheet's limit halts every channel, and level again the body settles. STOP (`stop.py`, B-8): its five sources, round the gate and every model -- a word, a hand held on it, the phone, a fall, its cell or heat -- each halting every channel, dropping the queue, cutting speech and settling; the cell and heat watched from `status()`. The reflexes (`reflexes.py`, B-15): picked up, put down, patted and risen after a fall, each played as the sheet's `reflexes` names. The word's own listener and the watchdog are to come | B-4 (2026-11-29), B-8, B-15 (2026-11-30) |
| `embodied/cerebellum/` | the motion engine (`motion.py`): an action into timed moves, every joint's range, speed and rest held, a few joints started at a time, channels waited for; `manner.py`, a feeling as tempo, size and light, and the mood beats; `idle.py`, breathing, a glance and a sway found from the sheet's frame, yielding to actions and frozen while it listens. Generators (a gait's numbers) are to come | B-9 (2026-11-30) |
| `embodied/basal_ganglia/` | the repertoire (`repertoire.py`): the sheet's actions and the learned ones, checked whole at start, found by any spelling, postures walked the quickest way, and trust (given, shown, ten clean runs watched, pin, forget) kept in a ledger in the body's own state folder. The gate (`gate.py`, B-8): the four questions every DO beat is asked, the classes (HANDS' four always ask), ROAM, the quiet hours, ASK FIRST (ten seconds of silence is a no) and every beat logged with its outcome | B-7, B-8 (2026-11-30) |
| `embodied/senses/` | readings into events (`events.py`: PICKED_UP, PUT_DOWN, PATTED, NEAR, HEARD, by a sense's kind), and the loop that reads the senses again and again and hands them to the fall reflex, a hand held (STOP), the cell and heat watch and the reflexes (`feel.py`) | B-15 (2026-11-30) |
| `embodied/psychic/` | the body's own door (`door.py`): GET /body/sheet, /body/status, /body/repertoire, POST /body/do, /body/say and /body/stop; the body itself always answered, the house only with the body's key, STOP by anyone. Until the voice is built a line takes the time it would take to say. Bluetooth and Wi-Fi are to come | B-10 (2026-12-01) |
| `embodied/hippocampus/` | events, kept and sent | to come |
| `turn/` | the daemon's turn, a client of the body program: `ears/`, `thinker/`, `voice/`, `words/`, `performance/`. Here: `performance/perform.py` (B-11), an answer performed as it streams -- each beat sent on at once, order kept by HOLDS and FLOWS, an action that asks handing its reading back, spoken over in two stages, only what was said and done remembered; `words/sayable.py`, every line made sayable (DAY-mon); and `performance/reader.py`: the format's reader, a model's answer as it streams into SAY, DO and MOOD beats (braces, RoverByteOS's old forms, tool calls), and the grammar a small model is held to. It knows no body: it is handed the actions it may name. The rest are to come | B-6 (2026-11-30) |
| `practice/` | the trial harness; shown, tried, found; the night | to come |
| `wrappers/_template/` | copy this to add a body: a sheet with every key explained where it stands, two actions, and a driver whose calls wait to be written (its own range check is written already) | B-5 (2026-11-29) |
| `wrappers/sim/` | a body with no hardware: its sheet, its ten actions, a driver that answers every call, the stick figure and the page it draws itself on (`python3 -m wrappers.sim`) | B-3 (2026-11-25) |
| `wrappers/pidog/` | the first body, SunFounder's PiDog: its sheet in the library's own servo angles, its driver (its own motion loop over the library's servo writes, and every trap of the library's covered), `standin.py` (a stand-in for the library, so it runs anywhere), its own tests, its 48 given actions and the pose it takes when lifted in `actions/` (three of them ask: they read a sense), and its reflexes in its sheet. It has not met the dog: its ranges wait on the bench (B-12) | B-13, B-14, B-15 (2026-11-30) |
| `tools/` | `bodycheck.py`, the body check, the one test a wrapper must pass, run dry and then live (`python3 -m tools.bodycheck wrappers/<body>`). `bodyd.py`, the body program as a service (`python3 -m tools.bodyd wrappers/<body> --state <its folder>`): it starts settled, runs the senses and the door, and halts and settles when stopped; the key is made in its state folder, owner only, the first time the door is opened to the house (B-10). Install and the service files are to come (B-37) | B-4 (2026-11-29) |
| `docs/` | pages on the code: `adding-a-body.md`, the five steps. The design itself is a book, kept in DAEMONS | B-5 (2026-11-29) |
| `tests/` | the checks: `python3 -m pytest` from the repository's root (`requirements-dev.txt`). It also finds each wrapper's own tests in its folder (`wrappers/<body>/test_<body>.py`), the only tests that may name a kind of body, and puts each wrapper that brings a `standin.py` through the body check on it | B-2 |

THE BRAIN's interface is not kept here: it is pinned by tag from a repository of its own (B-35).

**Rules the tests hold** (`tests/test_rules.py`): no `eval` and no shell anywhere in `embodied/`, `turn/`, `wrappers/` or
`tools/`; YAML is only ever read as data; nothing calls a driver's `command(raw)`; the word is spelled one way; and
**no code outside `wrappers/` names a kind of body**, in a name of its own or in a string (comments and docstrings
may). `tests/test_template.py` adds two for every wrapper: its driver loads on a computer without its maker's
library, and it does not use the body program's range check for its own.
