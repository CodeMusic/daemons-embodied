# The PiDog

SunFounder's robot dog is the first body: twelve joints, a speaker and microphone, eleven lights, a range finder, touch,
balance and a sense of where a sound came from, with a Raspberry Pi Zero 2 W inside. It comes with 48 actions, from SIT
and WAG to HIGH_FIVE.

**Its software has not met the dog yet.** It was written from SunFounder's own library and proved on a stand-in, so its
joints' safe ranges are still to be measured.

## Try it with no dog

```bash
python3 -m tools.bodyd wrappers/pidog --option standin=true
```

Then type it lines as in [Try it without a robot](Try-it-without-a-robot).

## Getting a dog ready

The whole list is in [its folder's page](https://github.com/CodeMusic/daemons-embodied/blob/main/wrappers/pidog/README.md). The order matters:

1. **Save its calibration first**: `~/.config/pidog/pidog.conf`, from the old card. A new card has none.
2. Make a card with the **64-bit** Raspberry Pi OS, and SunFounder's libraries.
3. Run the body check with **the servos' power off**.
4. Measure each joint's range **with its legs free**, on a stand or in your hands.
5. Run the body check live, on the floor, with room around it.
6. [Install the body program](Installing-on-a-body), and type it a line.

## What it does by itself

Lifted, it spreads its legs, wags and whoops. Set down, it stands. Patted, its lights warm, and it nods and wags. After a
fall it lies down, then stands once it is level.
