# Lyric Visualizer

Song lyrics as live visuals. It follows the song and shows the words big: sometimes one word filling the screen, sometimes a 4–5 word phrase, in the font you pick, or in a mix of fonts.

It runs three ways, and you can use all three at once:

| | What you need | How the lyrics get to Resolume |
|---|---|---|
| **Phone only** | The app on your phone | The free **NDI HX Capture** app broadcasts the phone screen as an NDI source |
| **Phone + bridge** | The app on your phone, the bridge on the Resolume computer | The bridge publishes an **NDI source with a transparent background** (1080p or 4K) |
| **Resolume plugin** | The bridge, plus the plugin in Resolume | A **Lyric Visualizer** source in Resolume's Sources panel, drawn by Resolume itself; its Font, Size and Next/Back buttons can be mapped like any other parameter |

The phone (or any browser) is the brain: it loads the lyrics, keeps time and decides what goes on screen. The bridge and the plugin draw what it sends.

---

## 1. Getting lyrics and keeping time

**Find lyrics.** Type the artist and title and press **Find lyrics**. Results marked **synced** have a time for every line (from LRCLIB, a free lyrics library), so the words land on time by themselves. Songs you load are saved on the device and work offline at the show (**Saved songs**).

**Paste lyrics.** Under **Paste lyrics**, paste synced lyrics (`[01:23.45] line`) or plain lines. Plain lines play at a steady pace; use **Tap** to keep them on time.

**Start it on time**, whichever fits the moment:
- **▶** when the song starts.
- **Tap: next line now** the moment the singer starts the next line. It jumps there. Tap a line in the list to jump to that line.
- **−¼s / +¼s** to nudge if it's early or late.
- **Listen & follow** listens through the microphone, recognises sung words, finds them in the lyrics and keeps the timing locked, including after the DJ skips or loops. Speech recognition on sung vocals over a full mix is hit-and-miss; it works best with clear vocals and the phone near a speaker. **Listen delay** (Output tab) adjusts for how late the recognition runs.
- **Name that song** records 8 seconds, names the song and where it is, loads synced lyrics and starts in place. It uses the AudD recognition service; paste your AudD token in the Output tab.

**Live words** shows the words as they're recognised, with no lyrics loaded. Use it when there are no lyrics to find (a live MC, an unreleased track).

**Setlist.** Load a song and tap **+ Add this song** to build the night's order; reorder with ▲▼. **Next song ▶** loads the next one ready to start (or press a Resolume button, see below). After the last line, the corner shows what's up next.

**Hide** blanks the lyrics on every output (instrumental breaks, speeches, the wrong song) without stopping the song. Press **Show** and they come back where the song is.

Keyboard (laptop): Space play/pause · → next · ← back · Enter tap · B hide/show lyrics · N next song · H hide controls · F full screen.

## 2. The look

**Words on screen**
- **Auto** follows the song. Fast verses show as phrases of up to 5 words, split where the singer breathes. Choruses, short lines and held notes hit one word at a time, full screen. Long runs of phrases get broken up so the screen keeps changing. The song's hook word (the most repeated word of the chorus) shows in the **Hook words** colour.
- **Phrases**: up to the **Phrase size** (3–6 words).
- **One word**: one word at a time, filling the screen.
- **Full lines**: each lyric line whole.

**Fonts**: 16 fonts are built in, all free to use and bundle (15 under the SIL Open Font License, one under Apache 2.0; see `web/fonts/LICENSES.md`).
- **Font pack** pairs a big font for single words with one for phrases. Packs: Bold, Editorial, Street, Retro, Clean, Handwritten, Mono, Mixtape.
- **One font**: tap any font.
- **Shuffle**: a different font for each line. Tap fonts to pick which ones are in the shuffle.
- **Add your own font**: any .ttf or .otf. It's kept on the device and sent to the bridge and the plugin, so every output uses it.

**Clean mode** for weddings, corporate and all-ages shows: explicit words are masked (`F***`) or left out, on every output.

**Placement**: *Centred*, or *Kinetic*, where each card lands at its own small tilt and offset for a more designed look. The phone, the NDI output and the plugin place each card the same way.

Also: UPPERCASE / as written / lowercase · words appear as they're sung, all at once, or all with the sung ones lit · entrance (pop, fade, slide up, zoom, cut) · text and hook colours · background (black, transparent, green screen) · size · glow · pulse to the music (uses the mic).

## 3. Phone only → NDI

1. Open the app on the phone. It needs an HTTPS address (see *Hosting the app* below) and works in Safari or Chrome. Use **Share → Add to Home Screen** so it opens full screen.
2. Install **NDI HX Capture** (iOS or Android), start a screen broadcast, then go back to the app and tap **Lyrics only** (tap the screen to bring the controls back).
3. In Resolume the phone shows up under **Sources → NDI**. Keep the background black and set the clip's blend mode to **Add** or **Screen** so only the words show.

## 4. Phone + bridge → NDI with transparency

On the Resolume computer (Mac or Windows, Python 3.10+):

- **Mac**: double-click `Start Lyric Bridge.command`. **Windows**: double-click `Start Lyric Bridge.bat`. The first run installs what it needs.
- Or from a terminal: `cd bridge && pip install -r requirements.txt && python -m lyricviz`

It prints two addresses. On the phone (same Wi-Fi), open the **https://…:8771** address and accept the certificate warning once: browsers only allow the microphone on HTTPS, and the bridge makes its own certificate. The app connects to the bridge by itself (Output tab → *Bridge: connected*).

In Resolume, **Sources → NDI → Lyric Visualizer** gives the lyrics with a transparent background. No keying needed.

Options: `--size 3840x2160`, `--fps 60`, `--ndi-name "Lyrics Main"`, `--ndi-background follow` (use the app's background instead of transparent), `--no-ndi`.
Other outputs: `http://localhost:8770/?output` is a clean output window (a second screen, a projector, or an OBS browser source). `http://localhost:8770/api/frame.png` is a snapshot of what NDI is sending.

If NDI doesn't start, install the free NDI Tools (ndi.video/tools), which include the NDI runtime.

## 5. Resolume plugin

The plugin draws the lyrics inside Resolume (Arena or Avenue 7.x+), so there's no NDI hop and it renders at your composition's resolution.

**Install**
1. Download the build for your computer from GitHub: the repository's **Actions** tab → latest **Lyric Visualizer** run → **Artifacts**: `LyricVisualizer-plugin-mac` (a `.bundle`, Apple silicon and Intel) or `LyricVisualizer-plugin-windows` (a `.dll`, 64-bit).
2. Copy it to `Documents/Resolume Arena/Extra Effects/` (or `Resolume Avenue`), and restart Resolume.
3. Mac only: the bundle isn't notarised, so clear the download flag once in Terminal:
   `xattr -dr com.apple.quarantine ~/Documents/Resolume\ Arena/Extra\ Effects/LyricVisualizer.bundle`
4. Start the bridge (it shares the fonts with the plugin through `Documents/Lyric Visualizer/Fonts`).
5. Drag **Sources → Lyric Visualizer** onto a clip. Until lyrics arrive it shows *waiting for the bridge on UDP 7400*.

**Parameters** (each one can be mapped to MIDI or the dashboard)
- **Font**: *From app*, or any of the 16 fonts. **Size**: 0.5 = the app's size. **Letters**, **Entrance**, **Words appear**: *From app*, or set here.
- **Pulse**: 0.5 = the app's amount. **Colours from app**: off uses **Red/Green/Blue**.
- **Next**, **Back**, **Tap next line**, **Play/Pause**, **Hide lyrics**, **Next song**, **Previous song**: control the app from Resolume.
- **Placement**: *From app*, *Centred* or *Kinetic*.
- **Pulse from**: *App (mic)*, *Resolume beat* (pulses on Resolume's BPM, no mic needed) or *Both*.
- **Listen port** (default 7400) and **Bridge address** (default `127.0.0.1:7401`; use the bridge computer's IP if the bridge runs on another computer).

Build it yourself: `cd resolume-plugin && python3 tests/run_tests.py` (CMake 3.16+, a C++17 compiler; it downloads Resolume's FFGL SDK). The plugin is `build/LyricVisualizer.bundle` on Mac and `build/Release/LyricVisualizer.dll` on Windows.

## 6. OSC (Resolume shortcuts, TouchOSC, lighting desks)

Send to the bridge on **UDP 7401**:

| Address | Does |
|---|---|
| `/lyric/next` `/lyric/prev` `/lyric/tap` | next card · back · the singer just started the next line |
| `/lyric/play` `/lyric/pause` `/lyric/toggle` `/lyric/restart` | transport |
| `/lyric/nudge <seconds>` | move earlier (−) or later (+) |
| `/lyric/song/next` `/lyric/song/prev` | next / previous song in the setlist |
| `/lyric/hide` · `/lyric/hide/set 1\|0` | toggle hiding the lyrics · hide (1) or show (0) |
| `/lyric/clean off\|mask\|skip` | clean mode |
| `/lyric/mode auto\|phrase\|word\|line` | words on screen |
| `/lyric/font <name or number>` | one font (a 0–1 fader picks across the 16) |
| `/lyric/pack <name>` · `/lyric/fontmode pack\|single\|shuffle` | font pack / font mode |
| `/lyric/style/<setting> <value>` | e.g. `/lyric/style/size 0.6`, `/lyric/style/anim fade`, `/lyric/style/color #ff3366` |

In Resolume: Preferences → OSC → Output to the bridge computer's IP, port 7401, then map buttons to these addresses. Button releases (value 0) are ignored, so one press is one step.

The bridge sends the lyrics to plugins on UDP 7400 (`/lyric/card`, `/lyric/word`, `/lyric/clear`, `/lyric/style`, `/lyric/level`). The message formats are listed at the top of `bridge/lyricviz/osc.py`.

## 7. Sandbox (experimental): a room's conversations become live AI images

Phones placed around a room listen to the conversations near them. The bridge picks out the imagery
in what people say, balances the conversations, and turns it into AI images 1-5 times a second that
melt smoothly into each other at 30 fps. They go out over NDI (under any lyrics) and to any browser.

**Free, on the computer you have.** The AI runs on the processor, with no graphics card and no cloud
bill: a one-step image model (SDXS) through Intel's OpenVINO, with a tiny fast decoder (TAESD). On a 4-core
laptop processor it makes about 3-5 keyframes a second at 576x320. An older dual-core MacBook manages
about one a second, which the melt keeps smooth.

```
pip install -r bridge/requirements-live.txt          # once
python -m lyricviz                                    # downloads the model (~3 GB) the first time you go live
```

Then open `https://<computer>:8771/sandbox/`:
- **Director** (that page): Start live AI; keyframes a second; reference strength; liquid wobble; how the
  room is balanced (blend everyone, rotate a spotlight, or favour what's shared); fairness; style; Claude
  (optional, off by default); words on screen; freeze; forget.
- **Listening phones**: `/sandbox/?listen&name=Kitchen`, one near each conversation (or type what you hear).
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
python -m lyricviz.localgen convert        # once, about 5 minutes (close other apps on an 8 GB Mac)
python -m lyricviz.localgen bench          # pictures a second at each size, on this Mac
python -m lyricviz --engine coreml --ai-process --profile show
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
processor first, and if the AI ever crashes or runs out of memory, the NDI output and lyrics carry on.

**AI on another machine** (a spare Mac, a gaming PC, or a rented cloud machine). On that machine:

```
cd bridge && LYRICVIZ_WORKER_TOKEN=<long random secret> python -m lyricviz.worker --https
```

It prints a certificate fingerprint. On the show Mac:

```
LYRICVIZ_WORKER_TOKEN=<same secret> python -m lyricviz --worker-url https://<machine>:8775 --worker-fingerprint <fingerprint>
```

Only a small reference picture and the prompt travel; the answer is one JPEG. If the worker stops
answering, the show Mac falls back to its own AI within a few seconds and switches back when the worker
returns (`--no-fallback` to turn that off). For a cloud machine, `bridge/deploy/worker-setup.sh` sets
it up; a compute-optimised Intel Xeon with 8+ cores (AWS c7i, Google C3) runs about twice this laptop's
speed, an NVIDIA GPU machine (`--engine torch`) much more. Allow port 8775 from your venue's address only,
and keep the token secret (it's never put on the command line of the process).

Privacy: what the phones hear stays in the bridge's memory for five minutes and is never written to disk.
Claude is off until the director turns it on; then the last minute of each conversation goes to the Anthropic API.

## Hosting the app

The app is the static `web/` folder. Phones need it on **HTTPS** for the microphone (Listen & follow, Name that song, pulse). Either:
- **Open it from the bridge** (`https://<computer>:8771`): no setup, but only while the bridge is running.
- **Put `web/` on any static HTTPS host** (Vercel, Netlify, GitHub Pages). Then the phone works anywhere, offline after the first visit, and can still connect to a bridge: Output tab → Bridge → `wss://<computer-ip>:8771/ws`. Open `https://<computer-ip>:8771` on the phone once first, to accept the bridge's certificate.

## Layout of this folder

```
web/              the app (no build step): index.html, js/, css/, fonts/ (OFL)
  js/lyrics.js    LRC parsing, word timing          js/analyze.js  cards: one word vs phrases, fonts
  js/layout.js    fitting words to the frame        js/player.js   clock, stepping, follow-by-listening
  js/renderer.js  canvas drawing                    js/live.js     live words mode
  js/sources.js   LRCLIB, AudD, saved songs         js/link.js     bridge connection
web/sandbox/      the room-to-images sandbox page (director, listener, camera, output)
bridge/           Python: HTTPS server, WebSocket hub, Skia renderer, NDI sender, OSC
  imagery.py      conversations -> balanced imagery     imagine.py  the director loop, Claude (optional)
  stream.py       live keyframes, references, backends  localgen.py free local AI (OpenVINO)
  melt.py         optical-flow melt between keyframes
resolume-plugin/  C++ FFGL source plugin (stb_truetype text, OSC listener)
shared/           layout test cases all three renderers are checked against
```

Tests: `cd web && node --test tests/*.test.js` · `cd bridge && python -m pytest tests` · `cd resolume-plugin && python3 tests/run_tests.py`. GitHub Actions runs all three and builds the Mac and Windows plugins on every push that touches this folder.
