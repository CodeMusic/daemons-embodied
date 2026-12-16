# daemons-embodied

**DAEMONS EMBODIED: a daemon in a robot body.** You talk to it; it answers as itself; and while it answers it wags,
sits or walks to you, because those movements are part of what it said. One body program for many bodies, and one
small wrapper for each kind of body. The first body is the SunFounder PiDog.

**Its foundations and its performance are built, and no robot has moved yet.** The sheet and the driver's eleven calls (B-2), a simulated
body that draws itself in a browser page (B-3), the body check, the one test a wrapper must pass (B-4), and the
wrapper to copy with [the page on adding a body](docs/adding-a-body.md) (B-5) are here, with their tests. **The
PiDog's wrapper is written and has not met the dog** ([wrappers/pidog](wrappers/pidog/README.md), B-13 and B-14):
its sheet, its driver, its 48 actions and its reflexes, proved on a stand-in for SunFounder's library until the dog is on
the bench. The performance is built and has only met the simulated body: the format's reader (B-6), the repertoire (B-7), the
gate and STOP (B-8), the motion engine (B-9), an answer performed as it streams (B-11), and the two minds that must
agree before a model's action moves the body (B-40; no models are connected to them yet, so a model's action is
refused and a person's, marked `"by": "person"`, is not). The body program runs as a
service with its own door (B-10): `python3 -m tools.bodyd wrappers/sim --option powered=false`, then
`curl localhost:4780/body/status`; `tools/install.sh <user>@<body> <wrapper>` installs it on a body over SSH, as a
service that starts with it (B-37). Run the tests with
`python3 -m pytest` (Python 3.11 or later, `requirements-dev.txt`), see the simulated body with
`python3 -m wrappers.sim`, and put it through the body check with
`python3 -m tools.bodycheck wrappers/sim --option powered=false`, then `--live`.

**New here? Start with [the wiki](https://github.com/CodeMusic/daemons-embodied/wiki)**: the simulated body in five minutes, then
the gate, STOP and the PiDog.

## The design

- **The book**: [DAEMONS-embodied.pdf](https://github.com/CodeMusic/DAEMONS/blob/main/docs/DAEMONS-embodied.pdf)
  (62 pages, nine drawings; DRAFT). Its source is `docs/manual-embodied/` in
  [DAEMONS](https://github.com/CodeMusic/DAEMONS), printed by `python3 tools/manual.py --book embodied --write`.
- **The design bible**: section 9.38 of DAEMONS' `docs/vision.md`.

## The design in eleven lines

1. **One body program, and one wrapper for each kind of body.** A wrapper is a sheet that describes the body and a
   driver that moves it. Adding a body is one folder.
2. **Actions are the only way a daemon moves.** Every action passes one gate. STOP is a reflex outside any model.
3. **The answer is words with `{ACTIONS}` in braces**, performed as beats in the order written.
4. **Actions belong to the body. The self belongs to the daemon.**
5. **A body is a device that carries a daemon**, by the companion's own device list, key, carry and SELF.
6. **A body learns in three ways: SHOWN, TRIED and FOUND.** A new action is untrusted until it has proved itself.
7. **Bluetooth for what is near and small, Wi-Fi for the rest, and the body always dials out.**
8. **The machinery takes THE BRAIN's regions.** A body is one more host.
9. **Python on the body**, in this repository.
10. **Where a body thinks is a setting**: ON BOARD, MESH or HYBRID. A frontier model only when asked for and approved.
11. **A body learns to speak as it learns to move**: its words start few and grow, each kept in its daemon's own voice.

## The first build

A SunFounder PiDog (the first kit, Robot HAT V4) with the Raspberry Pi Zero 2 W that is in it and an M5Stack LLM630
Compute Kit as its brain. If the pair works, it is the part every later body is built round.

## Where things are

[LAYOUT.md](LAYOUT.md) is the map of the code, kept true as it is written. [TODO.md](TODO.md) is the list of
tickets, B-1 onward: a mirror of the project's tickets in PRAXIS, rebuilt every night.

## What is not here

No ROM and nothing of Nintendo's. No key, password or network name. Nothing personal: no daemon's SELF, no
recording, no save. No licence has been chosen yet.

## Its siblings

- [DAEMONS](https://github.com/CodeMusic/DAEMONS): the design bible, the tools, and this design's book.
- [daemons-companion](https://github.com/CodeMusic/daemons-companion): the app, the hub and the devices; who a daemon
  is lives there.
- [daemons-praxis](https://github.com/CodeMusic/daemons-praxis): the event log a body's days are written in.
- [daemons-eudaimonia](https://github.com/CodeMusic/daemons-eudaimonia): the dashboard where its tickets are seen.

DAEMONS is said DAY-mons.
