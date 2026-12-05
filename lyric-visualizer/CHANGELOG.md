# Changelog

## 0.8.0 — 2026-12-05
Live words: faster and more accurate.
- Live transcription now uses **NVIDIA Parakeet TDT 0.6B** (on this computer, via onnx-asr) instead of Whisper. On our test songs it got ~75% of the sung words right about 1.1 s after each word, where Whisper got 50–65% 2–3 s late. It also doesn't invent text over instrumentals.
- Preparing tracks uses Parakeet too (81% of words right on its own, against 72% for Whisper turbo), and the same loaded model serves both.
- Whisper stays as the fallback: `--engine whisper` (or `mlx` / `faster`).
- First start downloads the Parakeet model (about 2.4 GB) once.

## 0.7.0 — 2026-12-03
Prepared tracks: words on the beat.
- **DJ's tracks** in the control page: drag in the DJ's files or folder (or Choose files / Choose folder). Each track is fingerprinted, its lyrics are looked up (LRCLIB; Musixmatch with your own licence key) and lined up with that exact file, or transcribed when none are found. Review and correct the words per track.
- Live, the playing track is recognised from its fingerprint in about 3 seconds and its words are shown on the beat (`--lead`, default 0.12 s early to cover NDI), following speed changes (turntable and key lock, ±10%), jumps and loops. Live transcription stays off while a prepared track plays, which frees the computer.
- Anything not prepared is still transcribed live; that now checks every 0.5 s on Apple Silicon Macs.
- "[Music]" and similar placeholders from the speech model are no longer shown as words.
- Bridge options: `--tracks-dir`, `--prep-model`, `--lead`, `--no-tracks`.

## 0.6.0 — 2026-12-03
It writes down the words as they're sung.
- **Listen & show the words**: the bridge listens to the music (microphone or a line in) and transcribes the singing in real time on this computer, with a speech model that runs offline (Whisper: on the Apple Silicon graphics chip with mlx-whisper, or the CPU with faster-whisper). Works on any song, including songs it has never heard; no lyric lookup and nothing prepared beforehand. Words reach NDI, the plugin and the page about 1–2 seconds after they're sung, laid out with the same rules and fonts as before.
- On by default: **Start Lyric Visualizer** starts listening straight away. The control page has the on/off button, the input picker, a level meter and what it's hearing.
- Guards against the speech model inventing text over music (quiet audio is skipped, repeated loops and stock phrases like "thanks for watching" are dropped).
- Bridge options: `--listen`, `--input`, `--list-inputs`, `--model`, `--engine`, `--step`, `--language`, `--listen-file`, `--no-listen`.
- Lyric lookup, paste and the setlist are still there for when you'd rather play known lyrics.

## 0.5.0 — 2026-12-03
Lyrics only, and it runs on one computer.
- **One computer, no phone needed**: double-click **Start Lyric Visualizer** and the control page opens in the browser on the Resolume computer, with NDI out to Resolume. A phone is now an optional controller that takes the listening and timing work off the computer.
- **The room-imagery sandbox has moved out** into its own project, **Room Visuals** (`room-visuals/` in this repository). Versions 0.3.0 and 0.4.0 of the Lyric Visualizer carried it; this version is the 0.2.0 lyric visualizer without it, so nothing of it installs or runs here.
- The start-up files are now named **Start Lyric Visualizer** (were *Start Lyric Bridge*).

## 0.2.0 — 2026-12-02
Show features.
- **Setlist**: build the night's order in the Song tab (reorder, remove), then **Next song** loads each one. Also from Resolume (plugin buttons **Next song** / **Previous song**, OSC `/lyric/song/next` `/lyric/song/prev`) and the N key. When a song ends the corner shows what's up next. Kept on the device.
- **Hide lyrics**: one button blanks the words on every output (phone, NDI, plugin) without losing your place; press again and they come back where the song is. Plugin button **Hide lyrics**, OSC `/lyric/hide` (toggle) or `/lyric/hide/set 1|0`, B key.
- **Clean mode** (Look tab) for weddings, corporate and all-ages shows: explicit words are masked (`F***`) or left out on every output, including Live words. OSC `/lyric/clean off|mask|skip`.
- **Kinetic placement** (Look → Placement): each card lands at its own small tilt and offset instead of dead centre. The phone, NDI and plugin place every card identically (shared test cases).
- Plugin: **Pulse from** *Resolume beat* (or *Both*) pulses the words on Resolume's BPM, with no mic needed. **Placement** can be set per clip.
- Saved lyrics now survive app updates (the offline cache kept only the app files).

## 0.1.0 — 2026-12-02
First version.
- App (phone, tablet, laptop): lyrics from LRCLIB, paste or saved songs; play, tap-to-sync, nudge; Listen & follow (speech recognition keeps the lyrics on time); Name that song (AudD); Live words.
- Auto layout: phrases of up to 5 words for fast lines, one word full screen for choruses, short lines and held notes; hook word in its own colour.
- 16 bundled OFL fonts, 8 font packs, shuffle, and your own .ttf/.otf.
- Bridge: serves the app over HTTPS on the LAN, NDI source with transparent background (Skia), browser output window, OSC control on UDP 7401, lyrics to plugins on UDP 7400.
- Resolume FFGL source plugin (macOS universal, Windows x64), built by GitHub Actions.
