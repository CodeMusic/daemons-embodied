# Adding a body

A new kind of body is **one folder**, and nothing else in the repository changes. The folder holds a *sheet*, which
describes the body, and a *driver*, which moves it.

1. **Copy the template**: `cp -R wrappers/_template wrappers/<your-body>`
2. **Fill in the sheet** from what the body really has. Measure its joints; do not take their ranges from the box.
3. **Write the driver's calls** for those parts. Write `stop()` first, and prove it first.
4. **Run the body check**, dry with the servos' power off, and then live.
5. **Draw its picture for the app.** Where it goes is not decided yet.

**[The full page](https://github.com/CodeMusic/daemons-embodied/blob/main/docs/adding-a-body.md)** takes each step in turn.

## The body check

```bash
python3 -m tools.bodycheck wrappers/<your-body>
```

It asks seven things: that the sheet makes sense, that every action can be run, that each ends where it says, that
`stop()` halts the body from the middle of any of them, that a target outside a joint's range is refused twice over, that
a fall brings the reflex, and that it all works with no network.

**Switch the servos' power off yourself for the dry run.** Nothing in the check can tell whether it is off.

## What never goes in the folder

It is public: no key, password or network name, and nothing personal.
