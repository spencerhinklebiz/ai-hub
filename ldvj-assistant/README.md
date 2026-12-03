# LD/VJ Assistant

A lighting and video assistant that listens to the music. It finds the beat, the ONE and the phrase, sees builds coming, and fires your Lightkey and Resolume cues on the drop. Ableton Link keeps everything on the same tempo.

| Mode | What it does |
|---|---|
| **Opener** | Runs the show alone, using only the `core` part of the rig and nothing bigger than energy 3. It saves the big moments for the headliner. |
| **Headliner** | Runs the show alone with the whole rig. You give it the set length and it builds across the set: it starts at 3 of 5, reaches 4 by 40% of the way through, allows one energy-5 moment every ~25% of the set, and opens up fully for the last quarter. |
| **Co-Pilot** | You busk and it backs you up. It counts you into every drop, fires a drop cue if one lands and you have nothing up, and flags (or culls) cues left open too long. |
| **TimeCoder** | Give it a song file. It writes a MIDI clip for Ableton with every cue on the beat grid, plus a cue sheet (CSV with bar.beat, seconds and 30 fps timecode). |

## Install (macOS)

```bash
cd ldvj-assistant
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
python -m ldvj run                          # listens to the default audio input
python -m ldvj run --audio-device "Scarlett" # pick an input by part of its name
python -m ldvj run --link lead              # Resolume/Lightkey/Ableton follow the tempo it hears
python -m ldvj run --mode opener --set-minutes 45
python -m ldvj run --demo                   # no audio? feed it a built-in test track
python -m ldvj run --demo mysong.wav        # or play a song into it in real time (silently)
python -m ldvj ports                        # list MIDI ports and audio inputs
```

Then open **http://localhost:8765**. Choose what it listens to (input and channels) under **Listening to** on the page; it's remembered. Add `--host 0.0.0.0` to drive it from an iPad on the same Wi-Fi.

Feed it the same audio the crowd hears: a mixer send, the DJ's booth out, or a mic as a last resort.

## Wiring

The default profile (`profiles/default.yaml`) follows a layered workflow. `profiles/simple.yaml` is the earlier flat version.

**Lightkey by name (recommended).** In Lightkey: Settings → External Control → **Enable OSC** (port 21600). On the assistant's **Setup** tab:
1. Type each cue's Lightkey name, or paste its address (control-click the cue → External Control → Copy OSC Address).
2. Press **Test** to see it on the rig, or **Test all** to walk through every cue.
3. **Save**.

The assistant then sends explicit activate/deactivate by name, so there's no MIDI-learn and no guessing whether a toggle is lit. For live state, set Lightkey's External Control → **Send Feedback To → LDVJ Assistant Feedback**. If Lightkey sends feedback, the Setup tab shows what's lit, and the assistant keeps its picture of the rig true even when you press cues by hand.

**Resolume by name.** In Resolume: Preferences → **Webserver** on (port 8080). On the Setup tab, **Read from Resolume**, pick the backgrounds layer and the blinder, strobe and blackout clips, then Save.

**Talking back to the assistant.** It listens for OSC on UDP 9000:

| Address | Does |
|---|---|
| `/ldvj/drop_now`, `/ldvj/build_now` | DROP NOW / Start buildup |
| `/ldvj/drop_next`, `/ldvj/drop_in <bars>`, `/ldvj/size <1-5>` | call a drop |
| `/ldvj/one`, `/ldvj/phrase`, `/ldvj/one_earlier`, `/ldvj/one_later` | fix the ONE and phrase |
| `/ldvj/nudge <ms>`, `/ldvj/resync`, `/ldvj/tap`, `/ldvj/bpm <bpm>` | the grid |
| `/ldvj/new_song`, `/ldvj/bigger`, `/ldvj/smaller`, `/ldvj/hold`, `/ldvj/blackout <0/1>`, `/ldvj/cull`, `/ldvj/mode <name>`, `/ldvj/fire <cue id>` | everything else |

Set `outputs: osc: status:` to get `/ldvj/status/bpm`, `/position`, `/section`, `/countdown` and `/song` every beat.

**Lightkey (MIDI, if you prefer it: `lightkey: via: midi`).** Lightkey's own priority does the layering: GLOBAL > mover effects > chase effects > baselines > colour looks.

| Channel | Lightkey group | Type | How the assistant uses it |
|---|---|---|---|
| 1 | Colour looks | toggle | One always up, following the section and energy. It presses only the new look, because Lightkey turns the old one off itself. Pressing the lit one again clears it. |
| 2 | Dimmer groups: Stage 36/37, Blinders 38/39, Floods 40/41, Washes 42/43, Movers 44/45 (baseline / party) | toggle | Stage, Floods and Washes are always up: baseline fade when it's gentle, beat-synced party when it's going. Blinders and Movers only come up when the energy calls for them (headliner only). |
| 3 | Mover movements | toggle | Up with the energy, from slow sweep to fast fan (headliner only). The assistant presses the old one off. |
| 4 | Chase effects | piano | Held through big grooves and drops, let go in breakdowns. Notes 40-42 are strikes and pulses. |
| 5 | Mover combo + dimmer-look effects | piano | Strikes on the ONE of each bar in a drop and on phrase tops in big grooves; pulses on every beat of a build's last 2 bars. |
| 6 | GLOBAL | piano | BLINDERS on the drop; BLACKOUT on the beat before a big drop and while Blackout is held; strobe through the last 2 bars of a build; big-moment global chase/look for size 4-5 drops. |

MIDI-learn each cue in Lightkey, then click its button in the assistant's cue list. The groups are set up in `profiles/default.yaml` under `groups:`. `replaces: true` means Lightkey turns the old cue off itself; `release: toggle` means press again to turn off; `note_off` means piano.

One thing to know about toggles: the assistant tracks what it has turned on. If you press toggle cues in Lightkey by hand while it's running in Opener or Headliner, the two can disagree. Use **Cull**, or switch modes, to reset.

**Resolume Arena (OSC, port 7000).**

| Layer | What | How the assistant uses it |
|---|---|---|
| 1 | Backgrounds, clips 1–5 (gentle → peak) | Always one up. It follows the section and the energy. |
| 2 | Live camera | Yours. The assistant never touches it; you can fire it from the cue list. |
| 3 | Audio-reactive FX | Opacity fades in over 4 beats for grooves, builds and drops, and fades out for breakdowns and intros. |
| 4 (top) | Blinder (clip 1), strobe blinder (clip 2), blackout (clip 3), all in **piano mode** | Held for exactly as long as the moment: it sends 1 to start, 0 to let go. |

To switch a single effect on or off instead of fading a layer, point a cue at that effect's `bypassed` parameter. There's an example in the profile.

**Ableton Link.** Turn Link on in Ableton, Resolume and Lightkey, then pick one of these:
- `lead`: the assistant sets Link's tempo and bar from what it hears, so everything locks to the DJ.
- `follow`: Ableton is the master. The assistant takes its tempo, phase and bar from Link and uses the audio only to read builds and drops.

**Ableton (TimeCoder).** Drag the `.cues.mid` file onto a MIDI track, start it at the song's first downbeat (the page shows that time), and set the track's MIDI To to the **LDVJ Assistant** or IAC port feeding Lightkey and Resolume. Light cues use their own notes and channels. Resolume's OSC cues are written as notes 60 and up on **channel 10**, so MIDI-map Resolume's clips to those notes. The CSV lists every note.

To record a live run into Ableton instead, arm a MIDI track that takes its input from **LDVJ Assistant** and let Opener or Headliner play.

## Fixing the grid

Every guess the analysis makes can be overruled. Once you correct something, it stays that way until you press **Back to auto**.

| Button | Key | |
|---|---|---|
| THIS IS THE ONE | `Space` | the beat you hit is beat 1 |
| ◀ Earlier / Later ▶ | `[` `]` | click to nudge the grid 5 ms, hold to keep pushing. The nudge sticks. |
| Resync | `R` | forget the nudges and snap onto the beat it hears right now |
| New song | `N` | a new song is playing (it also spots DJ blends by itself) |
| −0.1 / +0.1 BPM | | fine tempo |
| ◀ ONE / ONE ▶ | `←` `→` | the ONE is really a beat earlier/later. Use it when a drop is coming and it's too late to tap. A called drop moves with it. Also in the Drop panel. |
| Phrase starts here | `Shift+Space` | the beat you hit is the top of a phrase |
| ◀ bar / bar ▶ | | move the phrase start by a bar |
| ½ beat | | the grid is on the offbeat: slide it half a beat |
| Tap tempo, ½, ×2 | `T` | |
| Meter | | auto, 4/4 or 3/4. Use 4/4 for 12/8. Also `--meter 3`, or `meter:` in the profile. |

The same buttons can be mapped to a hardware controller. Use the `controls:` section of the profile (default: notes 0 to 8 on channel 16, listened for on the ports in `inputs.midi_in`).

## Steering

- **DROP NOW** (`Enter`): it drops right now. The drop fires on the nearest beat, and that beat becomes the top of a phrase.
- **Start buildup** (`U`): build look now, with the drop aimed at the next phrase top (at least 2 bars away). The strobe runs for the last 2 bars and the blackout on the last beat, then the drop. The build holds until the drop.
- **Drop at next phrase** (`D`), or **in 1, 2, 4 or 8 bars**: tells it a drop is coming. It counts down in bars.beats (`3.4 3.3 3.2 3.1 2.4 … 1.1`, or `2.3 2.2 2.1 …` in 3/4) and fires on the drop.
- **How big** (`1` to `5`): the size of the next drop. 5 means everything, including the blinder hit and a blackout on the beat before. In Opener mode the size is capped at 3.
- **Bigger / Smaller** (`↑` `↓`): moves the ceiling for the rest of the set.
- **Hold look** (`H`), **Blackout** (`B`), **Cull** (`C`).
- **Fire early**: fires cues this many milliseconds before the beat, to cover delay in your lighting or video chain.

## How it reads the music

- **Songs:** silence is **no song**: the lights settle on one calm look (cues tagged `waiting`). Sound after silence starts a song in its **intro**. When the tempo is found, it counts bars from the moment the song started, so the phrase is right early. A drop, or the kick coming in after the intro, locks the phrase start in. A winding-down outro with no kick is the **end** (cues tagged `end`), and silence goes back to no song.
- **DJ blends:** every song gets a fingerprint: harmony and key, its 16th-note kick and percussion pattern, and its overall sound, learned from its groove bars. When the music moves away from it and stays away for a few bars, a new song is playing. It's counted from the phrase where the blend started, and it gets fresh colours at the next phrase top. The page shows `song N · key`. The **New song** button (`N`) tells it yourself. It's most sure when the two tracks have different drums or a different sound. Two tracks with near-identical drums and the same feel may not be told apart until a breakdown or drop of the new one.
- **Phrases hold:** a groove, breakdown or build is decided at the top of a phrase and kept for the phrase. A fill can't flip it. Half a phrase of steady disagreement means the phrase count was off, and it re-counts from where the change began. A lone kick in a breakdown isn't treated as a drop.
- **Position:** the big number is bar.beat in the phrase (`8.4` is the last beat of an 8-bar phrase).

- **No kick yet:** a song starts in **intro**. The grid comes from hats, claps and chord changes. The ONE comes from where the chords change. Only gentle cues tagged `intro` play (energy 1 to 2, rising a little as the intro fills out). It still follows a build in the intro, and the first kick starts the groove, or the drop if it came after a build. Until the grid is solid, it waits to hear a drop instead of firing early.
- **3/4:** it compares how strong the downbeat evidence is in bars of 3 and bars of 4, and switches after about 8 beats of steady evidence. Set the meter by hand if you know it.
- **Beat:** it combines kick-band and full-range onsets and estimates the tempo from them, favouring 128 (change that with `--bpm`). It locks on the kick, not the offbeat bass, and keeps the grid in time as the music plays.
- **ONE and phrase:** big changes land on the ONE, and section changes land at the top of a phrase (8 bars by default; change `phrase_bars` in the profile).
- **Breakdown:** the low end drops out. It's called on the first beat it happens.
- **Build:** the low end is out and the highs, snare density or level are rising. The drop is predicted at the next phrase boundary, with a confidence that grows each bar. In autonomous modes, a predicted drop above 70% confidence fires exactly on the beat. If the drop doesn't come (a fake-out), it goes back to the build look.
- **Drop:** the low end comes back hard. It fires on that if nothing has fired yet, about 50 ms after the hit.

## Your rig

Copy `profiles/default.yaml`, edit it, and run with `--profile myrig.yaml`. Each cue has:

```yaml
- id: drop_full
  name: Drop - full rig
  group: lk_chase      # its group's mode (look / layer / accent / manual) is set under groups:
  energy: 4            # 1 gentle .. 5 everything
  zone: full           # core = Opener may use it; full = Headliner only
  tags: [drop]         # intro, ambient, breakdown, groove, build, drop, drop_hit, pre_drop, blackout, build_strobe
  on:  [{midi: {note: 43, ch: 1}}]                 # or {midi: {cc: 20, ch: 1, value: 127}}
  # on: [{osc: {target: resolume, address: /composition/layers/4/clips/1/connect, args: [1], off_args: [0]}}]   # piano clip
  # on: [{osc: {target: resolume, address: /composition/layers/3/video/opacity, fade: {from: 0, to: 1, beats: 4}}}]
  # off: [...]         # optional; note cues release with a note-off by default
  # hold_beats: 2      # accents let go on their own
```

## Tests

```bash
pip install pytest && python -m pytest
```

The tests use generated dance tracks with a known grid (`ldvj/synth.py`). They cover the tempo (124, 128 and 140), songs that start with no kick, 3/4 songs, the bars.beats countdown, moving the ONE with a drop called, locking on the kick rather than the offbeat, finding the ONE when a song starts mid-bar, the breakdown, build and drop bars, a drop fired on the beat in a live replay, the opener limits, the headliner arc, the co-pilot safety net and culling, the MIDI clip and cue sheet, OSC reaching a socket, and the web page's commands and upload.

## Not yet proven

- **Real music.** Everything has been tested on generated tracks. Real mixes, long DJ blends, half-time sections and genres without four-on-the-floor kicks will need tuning (the thresholds in `analysis.py`).
- **Real ports.** The virtual MIDI port, CoreMIDI controllers and Link with real peers were not tested on a Mac. Run `python -m ldvj ports` first to check them.
- **Lightkey's side.** How Lightkey releases a cue (note-off or toggle) depends on how you set up each cue. If a cue doesn't release, add an explicit `off:` to it in the profile.

## Automated cue learning (Setup tab)

- **Auto-check every cue:** fires each Lightkey cue by name, watches for the rig to answer, lets go, and marks ✓ / ✗ with how many DMX channels moved.
- **Auto-learn (MIDI):** for the MIDI route. It sends each cue's note on repeat while you control-click that cue in Lightkey → External Control → MIDI Learn, and moves to the next cue by itself once the lights answer.
- **How it sees the rig answer:**
  1. **sACN:** in Lightkey's DMX output settings, add an sACN output alongside your USB interface. The assistant listens on UDP 5568.
  2. Lightkey's MIDI feedback.
  3. Otherwise it asks you ✓/✗.
- The show pauses while it runs.
- **Fill the names in for me:** paste your cue names (or addresses copied with Copy OSC Address), one per line, and the assistant pairs them with its cues. Green means sure; yellow means check it. There's also an experimental option to read them from your `.lightkeyproj`.
- **From a screenshot:** screenshot Lightkey's Live view (⌘⇧⌃4 copies it to the clipboard), then press ⌘V in the Setup tab, or pick or drop the picture. It reads the cue names, uses each frame's title to place them, and fills the fields in. Names cut off with "…" turn yellow: finish those by hand. It reads with your Mac's own text recognition (free, offline) or with Claude if you add an Anthropic API key there (kept in the Keychain; better on crowded screens). Screenshot one or two frames at a time for the cleanest read.

## When things go wrong

- **All off** resets the rig: every cue off by name, all MIDI notes off, Resolume's piano clips let go, and the assistant forgets what it thought was up.
- **● Record set** saves the audio (FLAC), what the assistant heard, and every correction you made, to `recordings/<date_time>/`. `python -m ldvj replay recordings/<date_time>` plays it back through the analysis and lines it up with your corrections. That's the fastest way to get the assistant tuned on your music.
- The page shows **timing**: how late cues go out after the beat.

## Claude (MCP)

Add `http://localhost:8765/mcp` as an MCP server or custom connector. The tools:
- `get_status`
- `call_drop`, `drop_now`, `build_now`
- `fix_grid`, `steer`, `set_mode`
- `fire_cue`, `record`

It's local only, unless you start the assistant with `--host 0.0.0.0`.

## Updating

Click **Check for updates** at the top of the page. It's also checked a few seconds after the app starts, and the button turns green when a new version is ready. The window shows what's new. **Install update** downloads it, keeps your `profiles/my-rig.yaml`, `.venv` and settings, installs any new requirements, and restarts the app.

**No account or key needed** once the public update repo is live (github.com/spencerhinklebiz/ldvj-assistant). It holds only this app. Until then, the app falls back to the ai-hub repo: with no key if ai-hub is public, otherwise with a read-only GitHub token:
1. On github.com, go to your picture → **Settings** → **Developer settings** → **Personal access tokens** → **Fine-grained tokens** → **Generate new token**.
2. Under **Repository access**, choose **Only select repositories** → **ai-hub**.
3. Under **Permissions** → **Repository**, set **Contents** to **Read-only**. Generate the token.
4. Paste it into the Updates window. It's stored in your Mac's Keychain.

Your own settings go in `profiles/my-rig.yaml` (copy `profiles/default.yaml` and rename the copy). The assistant uses it automatically, and updates never touch it.

**Stable and Sandbox side by side.** Keep two copies, each in its own folder:
- **LDVJ Assistant** follows **Stable**: tested, for shows. It opens on http://localhost:8765.
- **LDVJ Assistant Sandbox** follows **Sandbox**: newest features, less tested. It opens on http://localhost:8766 and shows a yellow **SANDBOX** badge.

Each copy remembers its own channel, so **Check for updates** in each one only brings that channel's updates. Both can run at the same time. Each has its own `.venv`, `my-rig.yaml` and settings: copy your `profiles/my-rig.yaml` across if you want the same rig in both. They share the GitHub key in the Keychain, so you only paste it once.

You can still switch one copy's channel in the Updates window. If the app is running from a git checkout instead of the ZIP, the update runs `git pull`. The channel is stored in `.update.json` next to this README (`{"branch": "..."}`).
