from conftest import run_live

from ldvj.clock import BeatClock
from ldvj.director import Director
from ldvj.synth import make_track


def test_live_locks_to_the_kick_and_hits_the_drop(profile):
    y, sr, info = make_track(offset=0.37, layout=(("groove", 16), ("breakdown", 8), ("build", 8), ("drop", 16)))
    clock = BeatClock(120, anchor=0.0)             # start at the wrong tempo on purpose
    d = Director(profile, clock, "headliner")
    d.start_set(0, 10)
    la, acts, events = run_live(y, sr, clock, d)
    period = 60 / 128
    assert abs(clock.bpm - 128) < 0.3
    b = clock.beat_at(info["offset"] + 100 * period)
    assert abs(b - round(b)) * period < 0.03       # on the kick, not the offbeat
    drop_time = info["offset"] + 32 * 4 * period
    drop_on = [(t, a) for t, a in acts if a.kind == "on" and a.cue.has("drop")]
    assert drop_on, "no drop cue fired"
    first_drop_beat_time = clock.time_of_beat(drop_on[0][1].beat)
    assert abs(first_drop_beat_time - drop_time) < 0.06
    # the downbeat it settled on is the song's ONE
    assert clock.position(round(clock.beat_at(info["offset"]))).beat_in_bar == 0
    # breakdown look within a beat or so of the breakdown
    bd_time = info["offset"] + 16 * 4 * period
    bd = [t for t, a in acts if a.kind == "on" and a.why == "breakdown"]
    assert bd and bd[0] - bd_time < 2.5 * period
