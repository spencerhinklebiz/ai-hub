import numpy as np
import pytest

from ldvj.analysis import analyze_track
from ldvj.synth import make_track

LAYOUT = (("groove", 8), ("breakdown", 8), ("build", 8), ("drop", 16),
          ("breakdown", 8), ("build", 16), ("drop", 8))


@pytest.mark.parametrize("offset,bpm", [(0.37, 128), (1.1, 128), (2.0, 128), (3.3, 124), (0.8, 140)])
def test_offline_grid_sections_and_drops(offset, bpm):
    y, sr, _ = make_track(bpm=bpm, offset=offset, layout=LAYOUT)
    y = y + 0.003 * np.random.default_rng(0).standard_normal(len(y)).astype("float32")
    a = analyze_track(y, sr)
    assert abs(a.bpm - bpm) < 0.2
    period = 60 / bpm
    # the song's first kick is a beat on our grid (within 30 ms) and it is a ONE
    b = a.clock.beat_at(offset)
    assert abs(b - round(b)) * period < 0.03
    pos = a.clock.position(round(b))
    assert pos.beat_in_bar == 0
    k = pos.bar                                   # our bar number for the song's bar 0
    song = {(bar - k, s) for bar, s in a.sections}
    for expected in [(8, "breakdown"), (24, "drop"), (40, "breakdown"), (64, "drop")]:
        assert expected in song, (expected, sorted(song))
    assert [a.clock.position(d).bar - k for d in a.drops] == [24, 64]
    builds = [bar for bar, s in song if s == "build"]
    assert any(15 <= x <= 17 for x in builds) and any(47 <= x <= 49 for x in builds)


def test_phrase_override_from_a_person():
    y, sr, _ = make_track(offset=1.1, layout=LAYOUT)
    when = 1.1 + 2 * 60 / 128                      # "a phrase starts here", two beats into the song
    a = analyze_track(y, sr, first_downbeat=when)
    pos = a.clock.position(round(a.clock.beat_at(when)))
    assert (pos.beat_in_bar, pos.bar_in_phrase) == (0, 0)
