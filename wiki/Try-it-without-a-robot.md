# Try it without a robot

The simulated body is made only of its description. It answers everything a real one does and draws itself as a stick
figure. It needs Python 3.11 or later, and two small packages the last line below installs.

```bash
git clone https://github.com/CodeMusic/daemons-embodied.git
cd daemons-embodied
python3 -m pip install -r requirements-dev.txt
```

## See it

```bash
python3 -m wrappers.sim
```

Open <http://127.0.0.1:8765/>. The buttons are a hand on the body: tip it, pat it, switch its servo power.

## Have it perform a line

Start the body program, and leave it running:

```bash
python3 -m tools.bodyd wrappers/sim --option powered=false
```

In another terminal, type it a line:

```bash
curl -s localhost:4780/body/say -d '{"line": "Hello. {sit} I am sitting {wag} now. {fly}", "by": "person"}'
```

It answers with what really happened:

```json
{"said": ["Hello.", "I am sitting", "now."], "done": ["SIT", "WAG"], "asked": null, "cut": false, "dropped": ["{fly}"]}
```

It cannot fly, so that one is dropped and the words go on. Leave out `"by": "person"` and it says the words and does not
move: [The gate and STOP](The-gate-and-STOP) says why. Add `--idle` when you start it, and it breathes between actions.

## Run the checks

```bash
python3 -m pytest
```

```bash
python3 -m tools.bodycheck wrappers/sim --option powered=false
```

The second is **the body check**, the one test every body must pass ([Adding a body](Adding-a-body)).
**A simulated body cannot say whether a walk works.** Only a floor can.
