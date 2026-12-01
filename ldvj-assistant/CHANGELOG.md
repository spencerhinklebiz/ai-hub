# What's new

## v0.6.1
- Your ONE and phrase corrections hold for the rest of the song, through DJ blends too, since those stay on the phrase. When a new song starts after silence, it's counted fresh from its own start. Grid nudges always stay.

## v0.6.0
- **Spots new songs in a DJ blend.** Each song gets a fingerprint: its harmony (and key), its rhythm (where the kick and the percussion hit, in 16ths) and its overall sound. When the music moves away from that fingerprint and stays away, a new song is playing. It's counted from the phrase where the DJ brought it in, and it gets its own look at the next phrase top. Breakdowns, builds and drops don't count: only groove bars are compared.
- The page shows the song number and its key (e.g. `song 3 · A min`), and "sounds different" while a blend is under way.
- **New song** button (`N`) for when you know before it does.

## v0.5.0
- **Sections hold for the phrase.** Groove, breakdown or build is decided at the top of a phrase and kept for its 8 bars, so a fill or a missing kick can't flip it mid-phrase. If the music keeps disagreeing for half a phrase, the phrase count is corrected instead.
- **No song / Intro / End.** Silence shows **no song**, and the lights settle on one calm look. Sound after silence starts a song in its **intro**, and a winding-down outro is called the **end**.
- **Bars counted from the song start.** As soon as the tempo is found, it works out how many bars into the song you are, so the phrase is right before the first drop. A drop (or the kick arriving after the intro) then locks the phrase start in. A lone kick in a breakdown is spotted and ignored.
- **Nudges stick.** **◀ Earlier** and **Later ▶** nudge on a click and keep pushing while held (also the `[` and `]` keys), and the beat follower no longer pulls the grid back. **Resync** (`R`) snaps onto the beat it hears. There are ±0.1 BPM buttons for fine tempo. The grid also follows the music in small steps, so it doesn't jump.
- **Choose what it listens to.** Pick the audio input and the channels (for example inputs 3+4 on your interface) under **Listening to**. It's remembered next time.
- **Position shows bar.beat in the phrase** (e.g. `8.4`). The TimeCoder cue sheet counts bars from the start of the track.

## v0.4.0
- **Check for updates:** the button at the top of the page finds new versions and installs them in one click. Your `profiles/my-rig.yaml` and settings are kept.
- Your own rig goes in `profiles/my-rig.yaml`, which updates never overwrite.
- Double-click launcher for macOS: **Start LDVJ Assistant.command**.

## v0.3.0
- Layered Lightkey + Resolume workflow: colour and base dimmer looks, chases over the base, big-moment globals, BLINDERS / BLACKOUT / strobe.
- Resolume: backgrounds, a live camera layer (left to you), audio-reactive FX fades, and top-layer piano clips.

## v0.2.0
- Follows songs that start with no kick, using safe intro looks. Handles 3/4.
- Countdown in bars.beats (3.4 3.3 … 1.1). ◀ ONE / ONE ▶ nudges.

## v0.1.0
- First version: Opener, Headliner, Co-Pilot, TimeCoder; MIDI, OSC, Ableton Link.
