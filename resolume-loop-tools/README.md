# Resolume Loop Tools (v0.1.0)

Two tools for clips that weren't made to loop:

- **Loop Maker** turns a clip into a seamless loop, written as DXV, so it plays on plain Loop. No Bounce, nothing runs backwards.
- **Autopilot Early** starts each Autopilot move one fade early, so a 3-second fade finishes exactly as the outgoing clip ends. The cut where the old clip jumps back to its start disappears.

Both run on your Mac, beside Resolume. The first time you open one, it sets itself up, which takes a minute or two.

## Loop Maker

1. Double-click **Loop Maker.command**. Finder opens **Movies › Loop Maker**.
2. Drop clips into **Drop clips here**.
3. Loops appear in **Loops** as `<name> (loop).mov` (DXV). Originals move to **Originals**.
4. Check the join in **Loops › seam previews**: each preview plays the last 3 seconds of the loop, then the first 3.

### How it makes the loop

- It scans the clip for two moments that look alike and move the same way, then plays from the first to the second. The loop is shorter than the source, usually half to most of it.
- It blends the end of the loop into the frames just before its start, so the last frame flows into the first. A close match gets a short blend (about 0.4 seconds). A poor match gets a longer one, up to 2 seconds.
- **Blend style:** with `auto`, it checks whether the motion at the join can be tracked. If it can, it uses `morph`, which slides moving shapes into place. Otherwise it uses `dissolve`.

### Options

Run these from Terminal in this folder, or add them after the launcher:

```
.venv/bin/python -m rlt loop clip.mov other-folder/ --out ~/Desktop/Loops
  --codec dxv|hap|prores|h264   (default dxv)
  --blend auto|dissolve|morph   (default auto)
  --fade 1.5                    blend length in seconds (default: chosen per clip)
  --min-length 8                shortest loop in seconds (default: half the clip)
```

DXV is written as DXV3 normal quality, which has no transparency. Audio is left out.

## Autopilot Early

1. In Arena, open **Preferences › Webserver** and turn it on (port 8080).
2. Set Autopilot on your clips as usual (Next, Previous, Random, First or Last), and set the layer's fade time.
3. Double-click **Autopilot Early.command** and leave the window open.

When a clip has one fade time left (plus 0.12 seconds for timing), it connects the clip that Autopilot would pick. Resolume's own Autopilot can stay on: the clip is replaced before it ends, so Resolume's move never fires. If this tool ever misses, Resolume's move still happens. Time left is measured from how fast the clip actually plays, so speed changes are followed.

Options: `--layers 1,3` (only these layers), `--margin 0.2`, `--fade 3` (use this instead of the layer's fade), `--action next` (for layers where Resolume doesn't report an Autopilot setting), `--dry-run` (log only).

### First run on the rig

Double-click **Check Resolume.command** with a composition open. For each layer, it lists the fade time, the playing clip, its position and its Autopilot setting. It also saves the full composition to `resolume-composition.json` on your Desktop.

Resolume's API documentation couldn't be read while this was built. If Autopilot shows as `None`, run with `--action next`, or send that file over and the reader will be matched to your Resolume version.

## Tests

`python3 -m pytest tests` runs 12 tests on generated clips and a simulated Resolume. They cover finding the real repeat, DXV, HAP and ProRes output, morph, firing one fade early, speed changes, chaining and wrapping, Off and missing Autopilot, and dry run.
