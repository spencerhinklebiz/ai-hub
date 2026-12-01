"""TimeCoder: listen to a song file and write its cues.

Outputs
  <song>.cues.mid   a MIDI clip on the song's beat grid. Drop it on a MIDI track
                    in Ableton (lined up with the warped song's first downbeat)
                    and route that track to Lightkey / Resolume.
  <song>.cues.csv   a cue sheet with bar.beat, time and timecode for each cue.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .analysis import FeatureExtractor, StructureTracker, analyze_track
from .director import Director, Settings
from .profile import Cue, Profile

TPB = 480
VIDEO_CH = 10       # OSC-only (Resolume) cues ride on this MIDI channel in exported clips


@dataclass
class TimedAct:
    beat: int
    time: float
    kind: str
    cue: Cue
    why: str
    label: str


@dataclass
class TimecodeResult:
    bpm: float
    first_downbeat_time: float
    downbeat_beat: int
    duration: float
    sections: list
    drops: list
    acts: list[TimedAct]
    meter: int = 4

    def to_dict(self) -> dict:
        return {
            "bpm": self.bpm, "meter": self.meter, "first_downbeat_time": round(self.first_downbeat_time, 3),
            "duration": round(self.duration, 2),
            "sections": [{"bar": b + 1, "section": s} for b, s in self.sections],
            "drops": self.drops,
            "cues": [{"label": a.label, "time": round(a.time, 3), "kind": a.kind,
                      "cue": a.cue.id, "name": a.cue.name, "why": a.why} for a in self.acts],
        }


def load_audio(path: str | Path) -> tuple[np.ndarray, int]:
    import soundfile as sf
    y, sr = sf.read(str(path), dtype="float32", always_2d=False)
    if y.ndim > 1:
        y = y.mean(axis=1)
    return y, sr


def timecode(samples: np.ndarray, sr: int, profile: Profile, mode: str = "headliner",
             intensity: int = 5, bpm: float | None = None,
             first_downbeat: float | None = None, meter: str | int = "auto") -> TimecodeResult:
    ta = analyze_track(samples, sr, bpm=bpm, first_downbeat=first_downbeat,
                       phrase_bars=profile.phrase_bars, meter=meter)
    clock = ta.clock
    known_drops = sorted(ta.drops)
    # offline we already know where every section starts, so looks change on that exact bar
    section_at_bar = {b: sec for b, sec in ta.sections}

    settings = Settings(headliner_max=intensity, opener_max=min(3, intensity))
    d = Director(profile, clock, mode=mode, settings=settings)
    d.start_set(-1e6, minutes=1)        # a single song: the full ceiling is available
    st = StructureTracker(clock)
    acts: list[TimedAct] = []

    def record(new, beat):
        for a in new:
            acts.append(TimedAct(beat, clock.time_of_beat(beat), a.kind, a.cue, a.why,
                                 clock.position(beat).song_label()))

    fx = FeatureExtractor(sr)
    frames = fx.feed(samples, 0.0)
    cur_beat = None
    for f in frames:
        b = int(np.floor(clock.beat_at(f.t) + 1e-9))
        st.on_frame(f)
        if cur_beat is None or b > cur_beat:
            for beat in range((cur_beat + 1) if cur_beat is not None else b, b + 1):
                # offline we know where the drops are, so steer straight at them
                upcoming = next((x for x in known_drops if x >= beat), None)
                if upcoming is not None and upcoming - beat <= 16 * clock.beats_per_bar:
                    if d.steer.drop_beat != upcoming:
                        d.request_drop(upcoming, None)
                pos = clock.position(beat)
                if pos.is_downbeat and pos.bar in section_at_bar:
                    d.on_section(section_at_bar[pos.bar], pos.bar)
                if beat >= 0:
                    record(d.on_beat(clock.position(beat), st.state, clock.time_of_beat(beat)), beat)
            cur_beat = b
    # close everything at the end
    end_beat = int(clock.beat_at(len(samples) / sr))
    for group, (cue, _) in list(d.active.items()):
        acts.append(TimedAct(end_beat, clock.time_of_beat(end_beat), "off", cue, "end of song",
                             clock.position(end_beat).song_label()))
    return TimecodeResult(bpm=ta.bpm, first_downbeat_time=clock.time_of_beat(clock.downbeat_offset),
                          downbeat_beat=clock.downbeat_offset, meter=clock.beats_per_bar, duration=ta.duration,
                          sections=ta.sections, drops=known_drops, acts=acts)


# ---------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------

def _fallback_notes(profile: Profile) -> dict[str, tuple[int, int]]:
    """OSC-only cues (Resolume) get a MIDI note on channel 10 so they fit in a clip."""
    out, n = {}, 60
    for c in profile.cues:
        if not any("midi" in a for a in c.on):
            explicit = c.on[0].get("timecode_note") if c.on else None
            out[c.id] = (VIDEO_CH, int(explicit) if explicit is not None else n)
            n += 1
    return out


def note_map(profile: Profile) -> dict[str, tuple[int, int]]:
    """cue id -> (channel 1-16, note) used in the exported clip."""
    m = {}
    for c in profile.cues:
        for a in c.on:
            mi = a.get("midi")
            if mi and "note" in mi:
                m[c.id] = (int(mi.get("ch", 1)), int(mi["note"]))
                break
    m.update({k: v for k, v in _fallback_notes(profile).items() if k not in m})
    return m


def export_midi(res: TimecodeResult, profile: Profile, path: str | Path) -> Path:
    import mido
    nm = note_map(profile)
    mid = mido.MidiFile(ticks_per_beat=TPB)
    tr = mido.MidiTrack()
    mid.tracks.append(tr)
    tr.append(mido.MetaMessage("track_name", name="LDVJ cues", time=0))
    tr.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(res.bpm), time=0))
    tr.append(mido.MetaMessage("time_signature", numerator=res.meter, denominator=4, time=0))
    origin = res.downbeat_beat
    events = []   # (tick, order, msg)
    open_notes: dict[str, int] = {}
    for a in res.acts:
        if a.cue.id not in nm:
            continue
        ch, note = nm[a.cue.id]
        tick = max(0, (a.beat - origin) * TPB)
        if profile.release_style(a.cue.group) == "toggle":
            # a toggle cue is a short press to turn on, and another short press to turn off
            if a.kind == "on" or a.cue.id in open_notes:
                events.append((tick, 1, mido.Message("note_on", channel=ch - 1, note=note, velocity=127)))
                events.append((tick + TPB // 4, 0, mido.Message("note_off", channel=ch - 1, note=note, velocity=0)))
                if a.kind == "on":
                    open_notes[a.cue.id] = tick
                else:
                    del open_notes[a.cue.id]
            continue
        if a.kind == "on":
            if a.cue.id in open_notes:   # retrigger: close the old one first
                events.append((tick, 0, mido.Message("note_off", channel=ch - 1, note=note, velocity=0)))
            events.append((tick, 1, mido.Message("note_on", channel=ch - 1, note=note, velocity=127)))
            open_notes[a.cue.id] = tick
        elif a.cue.id in open_notes:
            # note-offs land a hair before the next downbeat so they never collide with a new note-on
            events.append((max(open_notes[a.cue.id] + 1, tick - 1), 0,
                           mido.Message("note_off", channel=ch - 1, note=note, velocity=0)))
            del open_notes[a.cue.id]
    for b, s in res.sections:
        events.append((max(0, (b * res.meter + res.downbeat_beat - origin) * TPB), -1,
                       mido.MetaMessage("marker", text=s)))
    events.sort(key=lambda e: (e[0], e[1]))
    last = 0
    for tick, _, msg in events:
        msg.time = tick - last
        tr.append(msg)
        last = tick
    out = Path(path)
    mid.save(str(out))
    return out


def _tc(t: float, fps: int = 30) -> str:
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d}:{int((s % 1) * fps):02d}"


def export_csv(res: TimecodeResult, profile: Profile, path: str | Path) -> Path:
    nm = note_map(profile)
    out = Path(path)
    with out.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["bar.beat", "seconds", "timecode_30fps", "action", "cue_id", "cue", "midi", "why"])
        for a in res.acts:
            ch_note = nm.get(a.cue.id)
            w.writerow([a.label, f"{a.time:.3f}", _tc(a.time), a.kind, a.cue.id, a.cue.name,
                        f"ch{ch_note[0]} note {ch_note[1]}" if ch_note else "", a.why])
    return out


def timecode_file(path: str | Path, profile: Profile, out_dir: str | Path | None = None,
                  **kw) -> tuple[TimecodeResult, Path, Path]:
    p = Path(path)
    y, sr = load_audio(p)
    res = timecode(y, sr, profile, **kw)
    od = Path(out_dir) if out_dir else p.parent
    od.mkdir(parents=True, exist_ok=True)
    mid = export_midi(res, profile, od / f"{p.stem}.cues.mid")
    csvp = export_csv(res, profile, od / f"{p.stem}.cues.csv")
    return res, mid, csvp
