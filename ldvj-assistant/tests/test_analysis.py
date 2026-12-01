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


def test_intro_without_a_kick():
    y, sr, _ = make_track(offset=0.37, layout=(("intro", 16), ("build", 8), ("drop", 16), ("breakdown", 8)))
    a = analyze_track(y, sr)
    assert abs(a.bpm - 128) < 0.2
    b = a.clock.beat_at(0.37)
    assert abs(b - round(b)) * 60 / 128 < 0.03                   # on the beat with no kick to go by
    pos = a.clock.position(round(b))
    assert pos.beat_in_bar == 0                                  # chord changes found the ONE
    k = pos.bar
    song = sorted((bar - k, s) for bar, s in a.sections)
    assert not any(s in ("breakdown", "drop", "groove") for bar, s in song if bar < 16)   # the intro stays an intro
    assert any(s == "build" and 15 <= bar <= 17 for bar, s in song)
    assert [a.clock.position(d).bar - k for d in a.drops] == [24]


@pytest.mark.parametrize("layout", [
    (("groove", 16), ("breakdown", 8), ("build", 8), ("drop", 16)),
    (("intro", 8), ("groove", 16), ("breakdown", 8), ("build", 8), ("drop", 16)),
])
def test_three_four_song(layout):
    y, sr, _ = make_track(offset=0.37, layout=layout, meter=3)
    a = analyze_track(y, sr)
    assert a.clock.beats_per_bar == 3
    assert abs(a.bpm - 128) < 0.2
    pos = a.clock.position(round(a.clock.beat_at(0.37)))
    assert pos.beat_in_bar == 0
    k = pos.bar
    drop_bar = sum(n for name, n in layout[:-1])
    assert [a.clock.position(d).bar - k for d in a.drops] == [drop_bar]


def test_meter_override():
    y, sr, _ = make_track(offset=0.37, layout=(("groove", 8),), meter=3)
    assert analyze_track(y, sr, meter=4).clock.beats_per_bar == 4
