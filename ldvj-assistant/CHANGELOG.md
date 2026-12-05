# What's new

## v0.13.0 (sandbox)
**It knows where it is in the song.** Under the beat grid: song 2, bar 41 of ~96 (43%) · groove bar 9 of ~16 · next change in ~7 bars (60%).
- It follows each section's length in bars and expects the dance-music blocks (8, 16, 32). It learns the lengths it actually hears and keeps them from set to set.
- It estimates how far through the song you are from how long songs have run.
- It knows which drop of the song this is.

**A more tasteful director:**
- Groove looks change on the song's own blocks (counted from where the section started), and at the change it expects.
- A fill on the last two beats before a change it's fairly sure of.
- A song's first drop stays below the very biggest; the 5 is saved for its later drop. A drop you call with a size still gets that size.
- Near the end of a song, the groove gives one party group back.

**Learn mode** (the new Learn tab). You run the lights; it fires nothing and watches:
- what you bring up and take down, bar by bar, against the section, the energy and the place in the song;
- how many groups you put on party, which you leave out, how long you hold a look, whether you change ahead of the music, and what's up at a drop.

It keeps all of this in learned/taste.json. Updates never touch that file, and each show counts a little less than the one after it, so it follows how you work now.

Every mode then leans on what it has learned, wherever it has seen enough: your favourite cues for the moment, your party count, the layers you leave out, your look length, your drop groups.

While you run, it makes its own choices quietly and scores how close they came to yours. Each show adds a bar to the chart on the Learn tab: that's how you watch it get better.

Co-Pilot learns too.

**How it sees what you fire:**
- cues you click on this page or play on your controller count straight away;
- to see cues you fire in Lightkey itself, run Setup → Auto-learn (MIDI) once, then in Lightkey set Send Feedback To "LDVJ Assistant Feedback".

A rig built from your layout gives every cue its own MIDI note for this, so build it again from your screenshot to get them.

## v0.12.1 (sandbox)
- **Contrast in the groove.** At most one or two fixture groups (stage, floods, washes, movers, blinders) are on their party cue at a time; the rest sit on their baselines. Each look change hands the party to different groups.
- **All on is saved for the drop.** A drop brings every group to party and holds a big-moment look (your Global-Trips) through the drop, along with the blinder hit.
- **Looks hold longer:** 16 bars in a groove instead of 8. Builds and drops are still counted in 8-bar phrases, so they land on time. Change it with `look_bars:` in your profile.

## v0.12.0 (sandbox)
**Your rig, built from your own Lightkey layout.** Setup tab → *Build it from my Lightkey layout* → paste a screenshot of the Live view.
- The assistant works out what each cue is for from its name and its frame:
  - Baseline and party looks, with numbered parties stepping up in energy.
  - Cool colours for calm parts, white saved for drops.
  - Chases, and big "global" looks for drops.
  - Mover positions and mover movements.
  - Blinder hits, blackouts before drops, and the Blackout button.
- It makes one group per frame, splitting a frame that mixes kinds (chases vs global trips, positions vs flyovers), with exactly your cues: no extras, nothing missing.
- You review it (group kind, each cue's energy, exact names), then *Use my layout*. Lightkey is driven by cue name; your Resolume setup is kept.

**Smoother songs:**
- **Lightkey stays on Link.** The assistant no longer sends Lightkey a tempo while Ableton Link is on (that put Lightkey's tempo back on manual).
- **Builds up instead of everything at once.** The base looks come up, then layers (floods, movers, chases, blinders) come in one per change, up to what the energy carries. Only a big drop brings everything.
- **Hears a song winding down,** including DJ outros that keep the kick going, and dials the layers back a bar at a time.
- **The music stopping eases the rig down** a layer per bar to the calm waiting look, instead of cutting everything.
- **A new song doesn't jump straight to a drop.** The kick arriving in a song's first bars is the groove starting, and the song's first phrase stays modest.

## v0.11.4 (sandbox)
- **Updates from a public ai-hub need no token either.** If the ai-hub repo is public, Check for updates reads it directly. A token is only needed while it's private.

## v0.11.3 (sandbox)
- **Updates without a GitHub token.** Check for updates looks first in a public repo that holds only the LD/VJ Assistant, so you don't need a GitHub account or key. Until that repo is live, it falls back to the old way (a token for the ai-hub repo).

## v0.11.2 (sandbox)
- **Fix: the audio input wouldn't open** ("audio input failed: ... unexpected keyword argument 'mapping'"). Choosing which inputs to listen to now works on any interface. If the input's normal sample rate won't open, the assistant tries 48 kHz and then 44.1 kHz.
- If the input sends complete silence, the status now says so and points to the Mac's microphone permission for Terminal.

## v0.11.1 (sandbox)
- **Stable and Sandbox side by side.** Each copy keeps its own channel, so Check for updates in the Sandbox copy brings Sandbox updates, and in the Stable copy, Stable ones.
- The Sandbox copy opens on port 8766 (Stable stays on 8765), so both can run at once. It shows a yellow **SANDBOX** badge.
- The start script now opens the right page by itself.

## v0.11.0 (sandbox)
**Cue names from a screenshot** (Setup tab → Fill the names in for me → From a screenshot):
- Take a screenshot of Lightkey's Live view (⌘⇧⌃4 copies it), press ⌘V on the Setup tab, or pick or drop the picture.
- The assistant reads the names and joins labels that wrap onto two lines. It uses each frame's title to tell apart cues with the same name (Party under *Stage* vs Party under *Washes*), then fills the cue fields in. Green means sure; yellow means check it.
- Names cut off with "…" are shown in yellow: finish them by hand.
- Two readers:
  - **This Mac:** built-in text recognition. Free, offline, nothing leaves the computer.
  - **Claude:** reads crowded screens better. Needs an Anthropic API key, which is kept in the Keychain.

## v0.10.0 (sandbox)
**Stress-tested.** A test that plays a long DJ set through the live path found and fixed:
- **Beat grid:** held steady through breakdowns and builds, snapped onto each drop, quick to lock on, and kept on the kick when hats or rimshots are busy. Typical error is now 2 ms (95% within 10 ms), down from 145 ms at the 95th percentile.
- **Drops:** they were being cancelled as "lone kicks" when the grid had drifted in a build. Now 8–9 of 9 land on the beat.
- **Kicks under a rolling bassline** are recognised by their attack.
- **Tempo:** 95 and 174 BPM no longer get mistaken for related tempos (126.8 and 116), and the tempo can't jump at a drop.
- **Drum fills** no longer move the ONE or look like a breakdown.
- **Crash fix:** a meter change mid-song could stop the analysis. Any error is now caught, counted and survived.
- **Auto gain:** a line input 30 dB down now works.

**Automated cue learning** (Setup tab):
- **Auto-check every cue:** fires each cue by name, checks the rig answered, and marks ✓ works / ✗ did nothing.
- **Auto-learn (MIDI):** sends each cue's note again and again while you click MIDI Learn in Lightkey, then moves on by itself once the lights answer.
- How it knows: Lightkey's DMX output over **sACN** (add an sACN output in Lightkey), or Lightkey's MIDI feedback; otherwise it asks you ✓/✗.

**Fill the names in for me:** paste your cue names or copied OSC addresses (or try your `.lightkeyproj`, experimental), and the assistant pairs them with its cues.

**All off:** every cue off by name, all MIDI notes off, Resolume's piano clips let go. Use it whenever the rig and the assistant disagree.

**Record set:** saves the audio, what the assistant heard and every correction you made, to `recordings/`. `python -m ldvj replay <folder>` plays it back and shows where you and the assistant disagreed. Send a recording over and it can be tuned on your real music.

**MCP:** Claude can read the show and steer it at `http://localhost:8765/mcp`.

**Timing on the page:** how late cues go out after the beat (stress test: 1.3 ms typical, 3.4 ms worst).

**Update channel:** Stable or Sandbox, in the Updates window.

## v0.9.0
- **Lightkey by name, no MIDI-learn.** The assistant drives Lightkey over OSC with each cue's name (`/live/*/cue/<Name>/activate` and `/deactivate`). Turn it on in Lightkey: Settings → External Control → Enable OSC.
- **No more guessing toggle state.** Every switch is an explicit on or off, so it doesn't matter whether a toggle was already lit.
- **Setup tab: the assistant makes its own assignments.**
  - For each Lightkey cue, type the name or paste the address copied from Lightkey, then press **Test** to light it on the rig.
  - **Test all** walks through every cue, one by one.
  - **Read from Resolume** pulls your real layers and clip names (turn on Preferences → Webserver). You pick the backgrounds layer and the blinder, strobe and blackout clips.
  - **Save** writes everything to `profiles/my-rig.yaml` and it's in use straight away.
- **Live state.**
  - Lightkey: if it sends MIDI feedback to the "LDVJ Assistant Feedback" port (External Control → Send Feedback To), the assistant follows what's really lit, including cues you press by hand.
  - Resolume: shows which clip is playing on each layer.
- **Two-way OSC.** Anything that sends OSC can drive the assistant on UDP 9000 (`/ldvj/drop_now`, `/ldvj/build_now`, `/ldvj/one`, `/ldvj/nudge 5`, `/ldvj/new_song`, …). It can also send its status (bpm, position, section, countdown, song) every beat.
- **Lightkey's beat follows ours:** tempo and the ONE, over OSC.

## v0.8.0
- **Your Lightkey show file, as wired:**
  - Colour looks and the five dimmer groups (Stage, Blinders, Floods, Washes, Movers) are toggles. Each dimmer group has a baseline fade and a beat-synced party mode. The assistant presses only the new cue, since Lightkey turns the old one off.
  - Mover movements are toggles.
  - The chase effects and the mover/dimmer effects are piano, as are the GLOBAL effects (top priority).
- **Strikes and pulses:**
  - A strike on the ONE of every bar in a drop, and on phrase tops in big grooves. Strikes rotate between your chase and mover-combo effects.
  - Pulses on every beat through the last 2 bars of a build.
- Opener mode keeps the Blinders and Movers dimmer groups, the mover movements and the big globals for the headliner.
- Co-Pilot understands toggles: pressing a lit cue again turns it off.
- TimeCoder clips press toggles with short notes instead of holding them.

## v0.7.0
- **DROP NOW** (Enter): it drops right now. The drop look, blinders and big-moment cues fire on the nearest beat, and that beat becomes the top of a phrase, so the 8-bar count is set from here.
- **Start buildup** (U): the build look comes in now and the drop is aimed at the next phrase top, at least 2 bars away. The strobe comes in for the last 2 bars and the blackout on the last beat, then the drop fires on the beat. The build holds until then; the analysis can't flip it back to groove. Use "in 4 / in 8" or ◀ ONE ▶ to move the drop.
- Both can be mapped to MIDI buttons (notes 12 and 13 on channel 16).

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
