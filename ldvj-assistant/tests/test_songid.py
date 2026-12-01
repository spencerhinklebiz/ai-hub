"""Telling songs apart in a DJ set: blends, keys, the New song button."""
import numpy as np
import pytest
from conftest import run_live

from ldvj.analysis import analyze_track
from ldvj.clock import BeatClock
from ldvj.director import Director
from ldvj.songid import estimate_key
from ldvj.synth import make_mix, make_track

LA = (("groove", 16), ("breakdown", 8), ("build", 8), ("drop", 16), ("groove", 16))
LB = (("groove", 16), ("breakdown", 8), ("build", 8), ("drop", 16), ("groove", 8))


def blend(key_shift=5, style="b"):
    a = make_track(layout=LA, seed=1)
    b = make_track(layout=LB, seed=2, key_shift=key_shift, style=style)
    return make_mix(a, b, start_bar=48, fade_bars=16)


@pytest.mark.parametrize("key_shift", [0, 5])
def test_a_blend_into_a_different_track_is_spotted(key_shift):
    y, sr, _ = blend(key_shift)
    a = analyze_track(y, sr)
    k = a.clock.position(round(a.clock.beat_at(0.37))).bar
    assert [x - k for x in a.songs] == [48]          # on the phrase the DJ brought it in


def test_breakdowns_builds_and_drops_are_not_new_songs():
    y, sr, _ = make_track(layout=LA + (("breakdown", 8), ("build", 8), ("drop", 16), ("groove", 16)), seed=1)
    assert analyze_track(y, sr).songs == []


def test_live_blend_gets_its_own_look(profile):
    y, sr, _ = blend()
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(0, 10)
    la, acts, events = run_live(y, sr, clock, d)
    changes = [e for _, e in events if e[0] == "song_change"]
    assert len(changes) == 1
    assert la.structure.state.song_number == 2


def test_new_song_look_comes_at_the_next_phrase_top(profile):
    from ldvj.analysis import GROOVE, StructureState
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(-10000)
    st = StructureState(section=GROOVE, energy=0.8)
    for b in range(0, 36):
        d.on_beat(clock.position(b), st, 0)
    d.on_song_change()
    acts = []
    for b in range(36, 72):
        acts += d.on_beat(clock.position(b), st, 0)
    new = [a for a in acts if a.kind == "on" and a.why == "new song"]
    assert new and all(a.beat == 64 for a in new)    # the top of the next phrase


def test_key_names():
    c_major_scale = np.array([1, 0, 1, 0, 1, 1, 0, 1, 0, 1, 0, 1], float)
    assert estimate_key(c_major_scale * np.array([3, 1, 1, 1, 2, 1, 1, 2, 1, 1, 1, 1]))[0] == "C maj"
    a_minor = np.zeros(12)
    a_minor[[9, 0, 4]] = [3, 2, 2]                 # A, C, E
    assert estimate_key(a_minor)[0] == "A min"


def test_new_song_button(profile):
    from ldvj.engine import Engine
    e = Engine(profile, dry_run=True)
    e.command({"cmd": "new_song"})
    assert e.director.new_song_pending
