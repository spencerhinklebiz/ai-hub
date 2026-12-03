# Room Visuals (experimental)

Phones placed around a room listen to the conversations near them. Room Visuals picks out the imagery in
what people say, balances the conversations, and turns it into AI images that melt smoothly into each
other at 30 fps, out over NDI (source **Room Visuals**) and to any browser.

This is a separate project from the Lyric Visualizer: its own folder, its own start-up, its own NDI source
and ports (8790/8791). Run either one, or both side by side.

## Start

- **Mac**: double-click `Start Room Visuals.command`. **Windows**: `Start Room Visuals.bat`. The first run
  installs what it needs, including the free local AI.
- Or: `pip install -r bridge/requirements.txt -r bridge/requirements-live.txt`, then `cd bridge && python -m roomviz`

Open the director page on this computer: **http://localhost:8790/sandbox/**

## How it works
Phones placed around a room listen to the conversations near them. The bridge picks out the imagery
in what people say, balances the conversations, and turns it into AI images 1-5 times a second that
melt smoothly into each other at 30 fps. They go out over NDI and to any browser.

**Free, on the computer you have.** The AI runs on the processor, with no graphics card and no cloud
bill: a one-step image model (SDXS) through Intel's OpenVINO, with a tiny fast decoder (TAESD). On a 4-core
laptop processor it makes about 3-5 keyframes a second at 576x320. An older dual-core MacBook manages
about one a second, which the melt keeps smooth.

```
pip install -r bridge/requirements.txt -r bridge/requirements-live.txt          # once
python -m roomviz                                    # downloads the model (~3 GB) the first time you go live
```

Then open `http://localhost:8790/sandbox/ (phones: https://<computer>:8791/sandbox/)`:
- **Director** (that page): Start live AI; keyframes a second; reference strength; liquid wobble; how the
  room is balanced (blend everyone, rotate a spotlight, or favour what's shared); fairness; style; Claude
  (optional, off by default); words on screen; freeze; forget.
- **Listening phones**: `https://<computer>:8791/sandbox/?listen&name=Kitchen`, one near each conversation (or type what you hear).
- **Output screen**: `/sandbox/?output`, or the NDI source in Resolume, or `/api/imagine/live.mjpg` in anything that shows a web image.
- **Camera reference**: `/sandbox/?camera` on a phone sends its camera as the reference picture.

**Reference** (`--reference`): `feedback` (default: each picture grows out of the last, a slow dream),
`camera:0` (a webcam on the bridge computer), a path to an image or video (videos loop), or `push`
(phone camera only). The reference sets the layout: low strength keeps its shapes, 0.8 (the default)
keeps the layout and repaints everything else, 1 ignores it. **Evolve** sets how fast the picture keeps
changing on its own (default 0.25: a fresh composition about every four seconds, drifting the whole time;
0 holds still until the room says something new).

Other generators (`--live-backend`): `local` (the default when OpenVINO or Core ML is installed), `remote` (see below), `fal` (cloud,
paid per image, needs `FAL_KEY`), `a1111` (an AUTOMATIC1111/Forge server on a GPU machine, `--a1111-url`),
`filter` (an offline test that is clearly labelled as not AI). Useful options: `--local-model sd-turbo`
(richer, about half the speed), `--local-device GPU` (Intel graphics), `--live-size`, `--melt-size`.

**Apple Silicon Macs (M1 and later).** The AI runs on the Neural Engine, a part of the chip that sits
idle during a show, so the CPU and GPU stay free for Resolume and Lightkey:

```
pip install -r bridge/requirements.txt -r bridge/requirements-apple.txt
cd bridge
python -m roomviz.localgen convert        # once, about 5 minutes (close other apps on an 8 GB Mac)
python -m roomviz.localgen bench          # pictures a second at each size, on this Mac
python -m roomviz --engine coreml --ai-process --profile show
```

`--compute gpu` uses the graphics chip instead (try both with `bench --compute gpu`; the Neural Engine
leaves the GPU to Resolume). On an Intel Mac, `requirements-live.txt` and OpenVINO as above.

**Resource manager** (on whenever live AI is). Every two seconds it checks the CPU, free memory, macOS
memory pressure, heat, how much Resolume and Lightkey are using, and whether the NDI output is keeping
its frame rate. When the machine gets busy it steps the AI down, cheapest first: browser preview rate,
then AI pictures a second, picture size, dissolve instead of melt, and finally fewer CPU cores. Pressure
moves it down at once; it only gives back after 12 seconds of headroom, so it doesn't see-saw. It never
raises anything above what the director set. The director page's **Resources** panel shows all of this,
what it's holding back and why, and tips (for example "close browsers on an 8 GB Mac").
`--profile show` (Resolume and Lightkey first), `balanced` (default), `max` (rehearsal or a machine only
for AI), `off`. `--ai-process` runs the AI in its own low-priority process: the show apps always get the
processor first, and if the AI ever crashes or runs out of memory, the NDI output carries on.

**AI on another machine** (a spare Mac, a gaming PC, or a rented cloud machine). On that machine:

```
cd bridge && ROOMVIZ_WORKER_TOKEN=<long random secret> python -m roomviz.worker --https
```

It prints a certificate fingerprint. On the show Mac:

```
ROOMVIZ_WORKER_TOKEN=<same secret> python -m roomviz --worker-url https://<machine>:8775 --worker-fingerprint <fingerprint>
```

Only a small reference picture and the prompt travel; the answer is one JPEG. If the worker stops
answering, the show Mac falls back to its own AI within a few seconds and switches back when the worker
returns (`--no-fallback` to turn that off). For a cloud machine, `bridge/deploy/worker-setup.sh` sets
it up; a compute-optimised Intel Xeon with 8+ cores (AWS c7i, Google C3) runs about twice this laptop's
speed, an NVIDIA GPU machine (`--engine torch`) much more. Allow port 8775 from your venue's address only,
and keep the token secret (it's never put on the command line of the process).

Privacy: what the phones hear stays in the bridge's memory for five minutes and is never written to disk.
Claude is off until the director turns it on; then the last minute of each conversation goes to the Anthropic API.
