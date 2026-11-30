# Adding a body

*DRAFT: every word here waits on the user's approval. The design is the book's Part 4, "The wrapper".*

**Adding a body means writing one folder**, `wrappers/<your-body>`: a sheet that describes the body and a driver
that moves it. Nothing else in the repository changes. No code outside `wrappers/` knows what kind of body it
runs, and a test holds that (`tests/test_rules.py`): if your body's name appears in the body program, the tools or
the tests, the tests fail.

There are five steps.

## 1. Copy the template

    cp -R wrappers/_template wrappers/<your-body>

The folder's name is a short plain one: small letters, digits and underscores, and not starting with an
underscore. Put the same name in the sheet as `body`.

## 2. Fill in the sheet from what the body has

`sheet.yaml` explains each of its keys where it stands. Change every line to what your body really has, and take
out what it has not.

- **Angles are degrees, lengths are metres, speeds are degrees a second**, on every body. A range that reads like
  radians, a length that reads like millimetres and a cell that reads like millivolts are each refused.
- **A joint's range is measured on this body**, not taken from the servo's own half turn. Those numbers are the
  sheet, and everything that keeps the body safe is held to them.
- **A body offers its joints, its maker's routines, or both.** With joints, an action can be keyframes. With
  routines, an action names one by its key, and the driver keeps the closed table of those keys. A body you can
  only command leaves `joints` out and gives its postures by name alone.
- **A sense is declared by its kind**, and each kind has fixed units. The sheet lists what each kind reads.
- **Give each posture its joints' angles**, so the body check can tell whether an action ends where it says, and
  name the one where STOP leaves the body as `settle`.
- **Its actions are one file each** in `actions/`. `raise.yaml` explains every key. Between them they must offer
  a way from where the body settles to every posture an action starts in: the body program walks that way by
  itself, and so does the body check.

To see everything wrong with the sheet, not only the first thing:

    python3 -m tools.bodycheck wrappers/<your-body>

## 3. Write the driver's calls for those parts

`driver.py` holds one class, `Driver`, with a call waiting to be written for each part. Write the ones your body
has and take out the rest.

| Call | What it does | Needed by |
|---|---|---|
| `connect()` / `close()` | open the hardware; leave it settled | every body |
| `status()` | its cell, its heat, whether it is upright, whether each part answers, what is still moving, where its joints are | every body |
| `stop()` | halt every channel now | every body |
| `settle()` | go to the posture the sheet names, and rest there | every body |
| `move(targets, ms)` | send joints toward angles, to arrive in `ms` | a body with joints |
| `run(native, args)` | run one of the maker's own routines by its key | a body with such actions |
| `sense(name)` | read one sense, in its kind's units | each sense it has |
| `play(sound)` / `hear()` | audio out, audio in | a body with a voice |
| `light(manner)` | show a manner on its lights or its face | a body with lights |

- **Write `stop()` first, and prove it first.** It is safe from any thread at any moment, and it waits for
  nothing: not for a lock another call holds, not for a move to finish, not for a reply from the hardware that
  may never come.
- **Nothing a model wrote reaches the driver.** It is handed names and numbers already checked against the sheet.
  It never passes a name on to anything that would run it: a routine is looked up in the driver's own closed
  table and found nowhere else.
- **The driver refuses a target outside the sheet's range itself**, from its own table. That check is written in
  the template already. The body program has its own, and the two share no code on purpose.
- **Bring the maker's library in inside `connect()`**, never at the top of the file, so that the sheet reads and
  the tests run on a computer that does not have it.
- **`move`, `run`, `settle`, `play` and `light` return at once.** What is still under way is told by
  `status().moving`, and where each joint was last sent by `status().pose`.
- **What the driver needs to find its hardware** (a port, an address) is an option of its own, given from the
  body's own configuration. It is never written in the repository.
- **A stand-in for the maker's library is worth writing** (`standin.py` beside the driver, as the PiDog's is): what
  the driver reaches, under the same names, behaving as the library's own source does. Give the driver an option
  `standin` that brings it in instead of the library. Then the body check runs on any computer
  (`--option standin=true`), and the tests put your driver through every line of it before the body is on the desk.
  Tests that name your body go in its own folder, as `test_<your-body>.py`: nowhere else may name it.

## 4. Run the body check dry, then live

    python3 -m tools.bodycheck wrappers/<your-body>           # dry
    python3 -m tools.bodycheck wrappers/<your-body> --live    # live
    python3 -m tools.bodycheck wrappers/<your-body> --option port=...   # an option of your driver's own

**Dry first: switch the servos' power off yourself.** The check makes the same calls dry and live, and nothing in
it can tell whether the power is off. It asks seven things:

1. The sheet is complete and its units make sense.
2. Every action resolves to something the driver can run, and none is missing its one line.
3. Every action ends in the posture it says it ends in.
4. `stop()` halts the body within its time from the middle of every action.
5. A target one degree outside a joint's range is refused by the body program, and again by the driver.
6. A fall, simulated, brings the reflex and nothing else.
7. The body still passes with no network.

Each comes back as *pass*, *fail*, *does not apply* or *not run*, with a line for everything it found.

**Then live, with the body on the floor and room around it.** It plays every action from every posture the action
may start in, and stops each one half way. Then it asks `stop()` again and again while another thread reads the
senses, which is how a `stop()` that waits its turn behind another call is found. Ctrl-C halts the body and ends
the check. Some things are found only live: where a maker's routine really ends, and a `stop()` that halts nothing.

It never runs an action whose class is *sends*, *spends*, *deletes* or *moves*, and it cannot run a generator yet.

## 5. Draw its 32 by 32 picture for the app, and name its kind

Its kind is named in the sheet: `body` is the short name, and `name` is what the app calls it.

**Where the picture is kept is not decided yet.** The app's pages for a body are built later, and this step waits
for them.

## What never goes in the folder

It is public. No key, password, token or network name; no daemon's SELF, no recording, nothing personal. A body
keeps those in its own configuration, outside the repository.

## What comes of it

The repertoire, the gate, the performance, the links, the app's pages and PRACTICE are all meant to come from the
sheet, with no code written for the body beyond its folder. Most of those are still to be built: today a wrapper
that passes the body check is one the rest can be built against.
