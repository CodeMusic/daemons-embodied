# wrappers/_template -- copy this to add a body

*DRAFT: every word here waits on the user's approval.*

A wrapper is one folder: a sheet that describes the body and a driver that moves it. This one is a small made-up
arm with every part a body can have, so that every key and every call is here to be read. It is not a body: its
driver's calls are not written.

| File | What it is |
|---|---|
| `sheet.yaml` | every key a sheet can hold, each explained where it stands |
| `actions/` | two actions, a pair: `raise.yaml` explains every key of an action's record |
| `driver.py` | the driver's calls, each waiting to be written; its own range check is written already |

    cp -R wrappers/_template wrappers/<your-body>
    python3 -m tools.bodycheck wrappers/<your-body>

[docs/adding-a-body.md](../../docs/adding-a-body.md) is the five steps.
