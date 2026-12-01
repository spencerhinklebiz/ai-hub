import csv

import mido
import soundfile as sf

from ldvj.synth import make_track
from ldvj.timecoder import TPB, note_map, timecode_file


def test_timecode_writes_a_clip_on_the_grid(profile, tmp_path):
    y, sr, info = make_track(offset=1.1, layout=(("groove", 8), ("breakdown", 8), ("build", 8), ("drop", 16)))
    wav = tmp_path / "song.wav"
    sf.write(wav, y, sr)
    res, mid, csvp = timecode_file(wav, profile, out_dir=tmp_path)
    assert abs(res.bpm - 128) < 0.1
    m = mido.MidiFile(mid)
    assert m.ticks_per_beat == TPB
    tempo = next(msg.tempo for msg in m.tracks[0] if msg.type == "set_tempo")
    assert abs(mido.tempo2bpm(tempo) - 128) < 0.1
    # every note lands on a beat; the drop note lands on the drop's bar
    tick, notes = 0, []
    for msg in m.tracks[0]:
        tick += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            notes.append((tick, msg.channel, msg.note))
    assert all(t % TPB == 0 for t, _, _ in notes)
    nm = note_map(profile)
    drop_ticks = [t for t, ch, n in notes if (ch + 1, n) in {nm[c] for c in ("chase_drop", "big_look", "big_chase")}]
    first_one_time = res.first_downbeat_time
    drop_time = info["offset"] + 24 * 4 * 60 / 128
    assert abs(first_one_time + drop_ticks[0] / TPB * 60 / 128 - drop_time) < 0.03
    # Resolume's OSC cues get a channel-10 note so they fit in the clip
    assert any(ch == 9 for _, ch, _ in notes)
    rows = list(csv.DictReader(csvp.open()))
    assert rows and {"bar.beat", "seconds", "timecode_30fps", "cue"} <= set(rows[0])
    assert any(r["cue_id"] == "lk_blackout" for r in rows)


def test_opener_timecode_stays_small(profile, tmp_path):
    y, sr, _ = make_track(layout=(("groove", 8), ("build", 8), ("drop", 8)))
    wav = tmp_path / "s.wav"
    sf.write(wav, y, sr)
    res, _, _ = timecode_file(wav, profile, out_dir=tmp_path, mode="opener")
    assert all(a.cue.zone == "core" and a.cue.energy <= 3 for a in res.acts if a.kind == "on")


def test_three_four_clip_has_the_right_time_signature(profile, tmp_path):
    y, sr, _ = make_track(meter=3, layout=(("groove", 8), ("build", 8), ("drop", 8)))
    wav = tmp_path / "waltz.wav"
    sf.write(wav, y, sr)
    res, mid, _ = timecode_file(wav, profile, out_dir=tmp_path)
    ts = next(m for m in mido.MidiFile(mid).tracks[0] if m.type == "time_signature")
    assert (res.meter, ts.numerator, ts.denominator) == (3, 3, 4)
