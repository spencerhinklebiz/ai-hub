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

Then open **http://localhost:8765**. Add `--host 0.0.0.0` to drive it from an iPad on the same Wi-Fi.

Feed it the same audio the crowd hears: a mixer send, the DJ's booth out, or a mic as a last resort.

## Wiring

**Lightkey (lights, MIDI).** On a Mac the assistant creates a virtual MIDI port called **LDVJ Assistant**. In Lightkey, enable that port as a MIDI input. For each cue, use Lightkey's MIDI learn and then click that cue's button in the assistant's **Cues** panel, so Lightkey learns the note. Out of the box, notes 36 to 50 on channel 1 go to the cues in `profiles/default.yaml`.

**Resolume Arena (video, OSC).** Turn on OSC input on port 7000 (Preferences → OSC). Out of the box, the video cues trigger composition **columns 1 to 6**, from gentle (1) to biggest (6). Build your deck that way, or edit the addresses in the profile.

**Ableton Link.** Turn Link on in Ableton, Resolume and Lightkey, then pick one of these:
- `lead`: the assistant sets Link's tempo and bar from what it hears, so everything locks to the DJ.
- `follow`: Ableton is the master. The assistant takes its tempo, phase and bar from Link and uses the audio only to read builds and drops. Use this when the music comes out of Ableton.

**Ableton (TimeCoder).** Drag the `.cues.mid` file onto a MIDI track, start it at the song's first downbeat (the page shows that time), and set the track's MIDI To to the **LDVJ Assistant** or IAC port feeding Lightkey and Resolume. Light cues use their own notes. Resolume's OSC cues are written as notes 60 and up on channel 2, so MIDI-map Resolume's columns to those notes. The CSV lists every note.

To record a live run into Ableton instead, arm a MIDI track that takes its input from **LDVJ Assistant** and let Opener or Headliner play.

## Fixing the grid

Every guess the analysis makes can be overruled. Once you correct something, it stays that way until you press **Back to auto**.

| Button | Key | |
|---|---|---|
| THIS IS THE ONE | `Space` | the beat you hit is beat 1 |
| ◀ ONE / ONE ▶ | `←` `→` | the ONE is really a beat earlier/later. Use it when a drop is coming and it's too late to tap. A called drop moves with it. Also in the Drop panel. |
| Phrase starts here | `Shift+Space` | the beat you hit is the top of a phrase |
| ◀ bar / bar ▶ | | move the phrase start by a bar |
| ½ beat | | the grid is on the offbeat: slide it half a beat |
| Tap tempo, ½, ×2, ±10 ms | `T` | |
| Meter | | auto, 4/4 or 3/4. Use 4/4 for 12/8. Also `--meter 3`, or `meter:` in the profile. |

The same buttons can be mapped to a hardware controller. Use the `controls:` section of the profile (default: notes 0 to 8 on channel 16, listened for on the ports in `inputs.midi_in`).

## Steering

- **Drop at next phrase** (`D`), or **in 1, 2, 4 or 8 bars**: tells it a drop is coming. It counts down in bars.beats (`3.4 3.3 3.2 3.1 2.4 … 1.1`, or `2.3 2.2 2.1 …` in 3/4) and fires on the drop.
- **How big** (`1` to `5`): the size of the next drop. 5 means everything, including the blinder hit and a blackout on the beat before. In Opener mode the size is capped at 3.
- **Bigger / Smaller** (`↑` `↓`): moves the ceiling for the rest of the set.
- **Hold look** (`H`), **Blackout** (`B`), **Cull** (`C`).
- **Fire early**: fires cues this many milliseconds before the beat, to cover delay in your lighting or video chain.

## How it reads the music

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
  group: lights        # cues in a group replace each other
  energy: 4            # 1 gentle .. 5 everything
  zone: full           # core = Opener may use it; full = Headliner only
  tags: [drop]         # intro, ambient, breakdown, groove, build, drop, drop_hit, pre_drop, blackout
  on:  [{midi: {note: 43, ch: 1}}]                 # or {midi: {cc: 20, ch: 1, value: 127}}
  # on: [{osc: {target: resolume, address: /composition/layers/2/clips/3/connect, args: [1]}}]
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
