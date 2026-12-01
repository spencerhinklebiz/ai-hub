from ldvj.clock import BeatClock


def test_position_and_downbeat_correction():
    c = BeatClock(bpm=120, anchor=0.0)      # a beat every 0.5 s
    assert c.position_at(0.01).label() == "1.1.1"
    assert c.position_at(1.01).label() == "1.1.3"
    c.mark_downbeat(1.04)                    # pressed a hair late on beat 2 -> that beat is the ONE
    assert c.position_at(1.01).beat_in_bar == 0
    assert c.position_at(1.51).beat_in_bar == 1


def test_phrase_mark_and_shift():
    c = BeatClock(bpm=120, anchor=0.0, phrase_bars=8)
    c.mark_phrase(2.0 * 3 + 0.02)            # beat 12 = bar 3
    p = c.position_at(6.01)
    assert (p.bar_in_phrase, p.beat_in_bar) == (0, 0)
    c.shift_phrase(1)
    assert c.position_at(6.01).bar_in_phrase == 7


def test_tempo_change_keeps_count():
    c = BeatClock(bpm=120, anchor=0.0)
    before = c.beat_at(10.0)
    c.set_bpm(128, 10.0)
    assert abs(c.beat_at(10.0) - before) < 1e-9
    assert abs(c.beat_at(10.0 + 60 / 128) - before - 1) < 1e-9


def test_tap_tempo():
    c = BeatClock(bpm=100, anchor=0.0)
    for i in range(6):
        c.tap(i * 60 / 126)
    assert abs(c.bpm - 126) < 0.5
    assert c.tempo_locked


def test_next_boundary():
    c = BeatClock(bpm=120, anchor=0.0, phrase_bars=8)
    assert c.next_boundary_beat(5, 8) == 32
    assert c.next_boundary_beat(31, 8) == 32
    assert c.next_boundary_beat(32, 8) == 64
