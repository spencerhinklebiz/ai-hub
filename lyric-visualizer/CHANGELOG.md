# Changelog

## 0.4.0 — 2026-12-02
Live AI on Apple Silicon, on other machines, and alongside the show apps.
- **Apple Neural Engine** (`--engine coreml`): on M1 and later Macs the AI runs on the Neural Engine, leaving the CPU and GPU to Resolume and Lightkey. `python -m lyricviz.localgen convert` builds the models once; `bench` shows what the Mac manages. Also a PyTorch engine for NVIDIA graphics cards and the Apple GPU (`--engine torch`).
- **Resource manager**: watches CPU, memory, macOS memory pressure, heat, Resolume and Lightkey, and NDI smoothness, and steps the AI down (preview rate, pictures a second, size, melt, CPU cores) before the show suffers; gives back slowly. Profiles show / balanced / max. Resources panel on the director page with what it's holding back and tips.
- **AI in its own low-priority process** (`--ai-process`): the show apps get the processor first, and an AI crash can't stop the NDI output.
- **Remote AI worker** (`python -m lyricviz.worker`): run the AI on a spare Mac, a PC or a rented cloud machine; token-protected, HTTPS with a pinned certificate; the show Mac falls back to its own AI if the worker goes away.
- Up to 10 keyframes a second on the director's slider for fast machines.

## 0.3.0 — 2026-12-02
Experimental sandbox: a room's conversations become live AI images.
- **Room listening**: phones around the room each follow one conversation (`/sandbox/?listen`). The bridge picks out the imagery and balances the conversations (blend, rotating spotlight, or what's shared, with a fairness control). Optional Claude extrapolation turns talk into visual metaphors (off by default).
- **Free live AI on a laptop processor**: a one-step model (SDXS) with OpenVINO and the tiny TAESD decoder makes about 3-5 keyframes a second on a 4-core CPU. No graphics card, no cloud bill. The model downloads once (~3 GB).
- **Evolve**: the AI's starting noise drifts slowly, so the picture keeps reshaping in small related steps instead of repainting the same image (director slider, default 0.25).
- **Melt**: keyframes morph into each other along their optical flow at 30 fps, with a slow liquid wobble, so 1-5 images a second play as smooth video.
- **References**: a video file, a webcam, a phone's camera (`/sandbox/?camera`), a still, or feedback (each image grows out of the last).
- Out over NDI (under any lyrics), `/sandbox/?output`, and `/api/imagine/live.mjpg`. Other generators: fal (cloud), AUTOMATIC1111/Forge, and an offline test filter that is labelled as not AI.
- Transcripts stay in memory for five minutes and are never saved.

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
