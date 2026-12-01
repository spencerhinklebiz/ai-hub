from ldvj.clock import BeatClock


def test_position_and_downbeat_correction():
    c = BeatClock(bpm=120, anchor=0.0)      # a beat every 0.5 s
    assert c.position_at(0.01).label() == "1.1"
    assert c.position_at(1.01).label() == "1.3"
    assert c.position_at(8.01).label() == "5.1" and c.position_at(8.01).song_label() == "5.1"
    assert c.position_at(17.01).label() == "1.3" and c.position_at(17.01).song_label() == "9.3"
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


def test_countdown_reads_bars_dot_beats():
    from ldvj.clock import countdown
    seq = [countdown(b, 4) for b in range(12, 0, -1)]
    assert seq == ["3.4", "3.3", "3.2", "3.1", "2.4", "2.3", "2.2", "2.1", "1.4", "1.3", "1.2", "1.1"]
    assert [countdown(b, 3) for b in (6, 5, 4, 3, 2, 1)] == ["2.3", "2.2", "2.1", "1.3", "1.2", "1.1"]


def test_three_four():
    c = BeatClock(bpm=120, anchor=0.0)
    c.set_meter(3)
    assert c.meter_locked
    assert [c.position(b).beat_in_bar for b in range(7)] == [0, 1, 2, 0, 1, 2, 0]
    assert c.position(24).bar == 8 and c.position(24).is_phrase_start
