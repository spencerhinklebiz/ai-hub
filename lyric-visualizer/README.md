# Lyric Visualizer

Song lyrics as live visuals, written down as they're sung. It **listens to the music and transcribes the singing in
real time, on this computer**: any song, including one it has never heard, with no lyrics database, no internet
and nothing prepared beforehand. The words go up big: sometimes one word filling the screen, sometimes a 4–5 word
phrase, in the font you pick, or in a mix of fonts.

## Quick start: one computer, nothing else

On the Mac (or PC) that runs Resolume:

1. Double-click **`Start Lyric Visualizer.command`** (Mac) or **`Start Lyric Visualizer.bat`** (Windows). The first
   run installs what it needs and downloads the speech model (a few minutes, needs Python 3 from python.org and
   internet once). If the Mac asks whether Terminal may use the microphone, click **Allow**.
2. The control page opens in your browser. It's already listening: **🎤 Listen & show the words** is on. Pick the
   **Input**: the microphone, or better, a line from the mixer (an audio interface input) so it hears the
   music cleanly.
3. In Resolume: **Sources → NDI → Lyric Visualizer**. The sung words come in with a transparent background.

That's all. It keeps working with the browser closed or hidden behind Resolume.

## Prepare the DJ's tracks (words on the beat)

Live transcription runs about 1 second behind and gets roughly one word in four wrong. If you can get the DJ's tracks before the
set (their thumb drive or a download link), prepare them and the words land **on the beat**:

1. In the control page, under **DJ's tracks**, drag the files (or the whole folder) onto the box, or press
   **Choose files** / **Choose folder**. They're copied to `Documents/Lyric Visualizer/Tracks` on this computer.
2. Each track is prepared in the background, about 1–2 minutes each: it's fingerprinted, its lyrics are
   looked up (LRCLIB, free; or Musixmatch with a licence key, under *Lyrics sources*) and lined up with that exact
   file, so extended mixes and edits are timed right. With no lyrics found, the words are transcribed instead.
3. Press **Words** on a track to check and fix the words (one line per sung line), then **Save words**.
4. During the set, it recognises a prepared track within about 3 seconds, follows the DJ's speed changes, jumps and
   loops, and shows each word as it's sung (0.12 s early by default, to cover the NDI hop; `--lead`). The status
   line says *Playing: Artist – Title · in sync*. Anything that wasn't prepared is transcribed live as before.

It must be the same file the DJ plays: a different edit or mix of the song won't be recognised (it falls back to
live transcription). Measured here: recognised 98 of 100 five-second clips, including at ±8% speed with and
without key lock; no false matches on songs that weren't prepared; words shown within about 20 ms of their
prepared times. How close those prepared times are to the singing depends on the lyrics found: with time-synced
lyrics most lines were within 0.1–0.2 s, and with transcription only, within about half a second.

**What to expect from live transcription.** Each word appears about 1–2 seconds after it's sung. It writes down what it hears, so
clear lead vocals come out well, while mumbled, shouted, heavily effected or buried vocals come out partly wrong
(roughly 1 word in 3 to 1 in 2 on a busy mix with a microphone). A line feed from the mixer is clearer than a
microphone in the room. Clean mode (Look tab) works on what it hears too.

**Speed and accuracy settings** (start the bridge from a terminal to change them):
`--model tiny|base|small|medium|turbo` (bigger: more accurate, slower; default *small* on Apple Silicon
Macs, which use the graphics chip, *base* elsewhere), `--step 0.5` (seconds between passes: lower is quicker if
the computer keeps up), `--input "USB Audio"` (`--list-inputs` lists them), `--language es`.
Test it without a microphone: `--listen-file song.mp3` plays a file into it in real time.

The status line under the button shows how long each pass takes; if it says the computer is struggling to keep
up, use a smaller model.

## How fast and how accurate is live?

Measured on four test songs (75 s each, full mix, words checked against the real lyrics):

| Live engine | Words right | Delay after each word ends |
|---|---|---|
| **Parakeet TDT 0.6B** (default from 0.8.0) | ~75% | ~1.1 s (median) |
| Whisper small (0.6–0.7 default) | 50–65% | 2–3 s |
| Prepared track (fingerprint) | the prepared words | on the beat (median +0.02 s) |

A word can't be written down before it has been sung, so live transcription can never be instant: the
only way to have words up on time (or early) is a prepared track. Bridge option `--engine whisper` goes back
to Whisper.

## Other ways to run it

| | What you need | How the lyrics get to Resolume |
|---|---|---|
| **Computer only** (above) | The bridge on the Resolume computer; control it in a browser on the same computer | **NDI source with a transparent background** (1080p or 4K) |
| **Computer + phone** | The same, plus a phone as the controller | Same NDI source. The phone does the listening, timing and lyric lookups, which takes that work off the computer, and lets you run it from anywhere in the room |
| **Phone only** | The app on your phone | The free **NDI HX Capture** app broadcasts the phone screen as an NDI source |
| **Resolume plugin** | The bridge, plus the plugin in Resolume | A **Lyric Visualizer** source in Resolume's Sources panel, drawn by Resolume itself; its Font, Size and Next/Back buttons can be mapped like any other parameter |

The control page (in a browser on the computer or a phone) is the brain: it loads the lyrics, keeps time and decides what goes on screen. The bridge and the plugin draw what it sends.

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

## 4. Bridge → NDI with transparency (computer only, or with a phone)

On the Resolume computer (Mac or Windows, Python 3.10+):

- **Mac**: double-click `Start Lyric Visualizer.command`. **Windows**: double-click `Start Lyric Visualizer.bat`. The first run installs what it needs, then the control page opens on this computer (`http://localhost:8770`).
- Or from a terminal: `cd bridge && pip install -r requirements.txt && python -m lyricviz`, then open `http://localhost:8770`.

The control page on the computer connects to the bridge by itself (Output tab → *Bridge: connected*). Listen & follow, Name that song and pulse work there too, using the computer's microphone.

**To use a phone as the controller instead** (or as well): on the phone (same Wi-Fi), open the **https://…:8771** address the bridge prints and accept the certificate warning once (browsers only allow the microphone on HTTPS, and the bridge makes its own certificate). The phone then does the listening and timing, which keeps that load off the show computer.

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
bridge/           Python: HTTPS server, WebSocket hub, Skia renderer, NDI sender, OSC
resolume-plugin/  C++ FFGL source plugin (stb_truetype text, OSC listener)
shared/           layout test cases all three renderers are checked against
```

Tests: `cd web && node --test tests/*.test.js` · `cd bridge && python -m pytest tests` · `cd resolume-plugin && python3 tests/run_tests.py`. GitHub Actions runs all three and builds the Mac and Windows plugins on every push that touches this folder.
