# ISV Surround

A surround processor for DJ and live electronic sets. It sits **after the DJ mixer**,
takes the mixer's master and FX send, and drives up to 8 speakers: mains, subs, a
surround ring, and far speakers (a ridge, a canyon wall). It includes stem splitting,
8 surround effects, a rig calculator with mic auto-align, and light sync over OSC and MIDI.

## Wiring

```
Decks ─► DJ mixer ─┬─ Master out L/R ──► interface inputs 1-2
                   ├─ FX send L/R ─────► interface inputs 3-4   (the DJ's "surround send")
                   └─ Booth out ───────► booth monitor (direct: the DJ hears no added delay)
Measurement mic (auto-align only) ─────► interface input 5

Interface outputs (default layout, change it in the Rig tab):
 1 K12.2 Left   2 K12.2 Right   3 Subs (linked)   4 K10.2 Rear Left
 5 K10.2 Rear Right   6 K10.2 Far (ridge)   7 Rokit Side Left   8 Rokit Side Right
```

Everything leaving the processor shares one 32 ms engine delay, plus each speaker's
alignment delay. The audience doesn't hear it (it is like standing 11 m further back),
and the DJ doesn't either, because booth and headphones come straight from the mixer.

## Install (Mac)

1. Install Python 3.9 or newer from python.org if `python3` isn't on the Mac.
2. Double-click `setup.command` (once). It makes a `.venv` folder and installs numpy,
   scipy, sounddevice, mido and python-rtmidi.
3. Double-click `demo.command` to try it with a built-in test track and no hardware, or
   `start.command` to run it with the interface. The control page opens at
   http://localhost:8080. A phone on the same Wi-Fi can use the address printed in the
   terminal window.

Command line: `python -m isv_surround --help`. Useful flags: `--devices` (list
interfaces), `--device "PreSonus"`, `--render in.wav out.wav --fx orbit,upmix`
(process a stereo file to an 8-channel WAV, for example to audition on 8 tracks in Ableton).

## What's in it

| Part | What it does |
|---|---|
| Stem splitter | Real-time signal processing (no AI). Splits the master into kick, bassline, drums, vocal, tonal, side, attack and tail. The parts sum back to the track exactly, so nothing is lost. |
| Orbit Delay | Each repeat moves to the next spot around the room. Echoes are shifted to land on the beat after each speaker's alignment delay. |
| Upmixer | Sends a stereo track's width to the ring. The centre stays on the mains. |
| Bloom | Hits stay up front; their tails open out into the room. |
| Band Zones | Three bands (above 160 Hz), each placed or moved; "drift" pushes the highs to the back. |
| Spatial Chase | Beat-synced gate stepping around the speakers. Each step is sent to the lights. |
| Fly-by | A sound (or a built-in riser) swoops through the room with Doppler. |
| Spatial Reverb + Far Throw | 8-line reverb with a different tail in every speaker. "Throw" sends one beat to the far speakers as an echo; "Grow" opens the reverb over a few bars. |
| Grain Cloud | Freezes a moment and scatters slices around the room. |
| Drag Pad | Drag on the map to place a sound. |
| Low-end split (Rig tab) | Optional: kick to the mains, bassline to the subs, built from the splitter. |
| Rig calculator | Speaker positions → delays and levels, plus a map of where the low end cancels. |
| Auto-align | A sweep through each speaker, recorded by the mic, sets the trims. |
| Light sync | Beats, drops, breakdowns, chase steps and effect moves go out as OSC and MIDI. OSC in lets the LD/VJ Assistant (or anything else) send beats and fire effects. |
| Stems for your own sets | `tools/separate_stems.py` batch-separates a folder with Demucs (`pip install demucs`) for Ableton. |

Panning uses distance-based amplitude panning, which works for any speaker layout and
assumes no sweet spot. Surround speakers are delayed so the mains always arrive first
(the precedence effect), which keeps the show anchored to the stage for everyone.

## Light sync

The OSC addresses and MIDI notes are listed on the Light sync tab. MIDI goes out on a
virtual port named "ISV Surround"; map its notes in Lightkey's MIDI settings. The OSC
target ports for Lightkey and Resolume are placeholders: set them to the ports those
apps show in their OSC settings.

## Development

```
pip install -r requirements.txt pytest
python -m pytest -q tests
python tools/export_default_layout.py   # after changing config.DEFAULT_LAYOUT
```
Settings and the saved layout live in `~/.isv_surround/` (override with `ISV_SURROUND_DATA`).
