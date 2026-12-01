"""DROP NOW and Start buildup."""
import time

from ldvj.analysis import BUILD, GROOVE, LiveAnalyzer, StructureState
from ldvj.engine import Engine


def engine(profile, mode="headliner"):
    e = Engine(profile, mode=mode, dry_run=True)
    e.director.start_set(time.monotonic() - 3600)          # late in the set: full ceiling
    return e


def test_drop_now_fires_and_locks_the_phrase(profile):
    e = engine(profile)
    e.command({"cmd": "drop_now"})
    fired = [l for l in e.router.log if l["kind"] == "on"]
    assert any("drop (by hand)" in l["why"] for l in fired)
    assert any(l["cue"] in ("lk_blinders", "res_blinder") for l in fired)
    pos = e.clock.position_at(time.monotonic() + 0.01)
    # the beat it was pressed on is now the top of a phrase (and the person's correction holds)
    assert e.clock.phrase_locked and e.clock.downbeat_locked
    assert pos.bar_in_phrase == 0 and pos.beat_in_bar in (0, 1)


def test_drop_now_works_in_copilot_too(profile):
    e = engine(profile, mode="copilot")
    e.command({"cmd": "drop_now"})
    assert any("drop (by hand)" in l["why"] for l in e.router.log)


def test_start_buildup_aims_at_the_next_phrase_top(profile):
    e = engine(profile)
    e.command({"cmd": "build_now"})
    target = e.director.steer.drop_beat
    now_b = round(e.clock.beat_at(time.monotonic()))
    p = e.clock.position(target)
    assert (p.bar_in_phrase, p.beat_in_bar) == (0, 0)
    assert target - now_b >= 2 * e.clock.beats_per_bar
    assert any(l["why"] == "build (by hand)" for l in e.router.log)
    # then on the beats: strobe two bars out, the breath, the drop
    st = StructureState(section=BUILD)
    acts = []
    for b in range(target - 9, target + 1):
        acts += e.director.on_beat(e.clock.position(b), st, time.monotonic())
    on = {(a.beat - target, a.cue.id) for a in acts if a.kind == "on"}
    assert (-8, "res_strobe") in on and (-1, "lk_blackout") in on
    assert any(d == 0 and a.why.startswith("drop on the beat") for d, a in
               [(a.beat - target, a) for a in acts if a.kind == "on"])


def test_a_forced_build_holds_until_its_drop():
    # a groove with the kick all the way through: on its own the analysis would call it "groove"
    from ldvj.clock import BeatClock
    from ldvj.synth import make_track
    y, sr, info = make_track(layout=(("groove", 40),))
    clock = BeatClock(128, anchor=0.0)
    la = LiveAnalyzer(sr, clock)
    P = 60 / 128
    split = int((0.37 + 12 * 4 * P) * sr)
    for i in range(0, split, 512):
        la.feed(y[i:i + 512], i / sr)
    assert la.structure.state.section == GROOVE
    b = round(clock.beat_at(split / sr))
    target = clock.next_boundary_beat(b, 8)
    if target - b < 8:
        target += 32
    la.structure.force_build(b, target)
    seen = []
    for i in range(split, len(y), 512):
        la.feed(y[i:i + 512], i / sr)
        if clock.beat_at(i / sr) < target - 1:
            seen.append(la.structure.state.section)
    assert seen and set(seen) == {BUILD}            # held until the drop it was aimed at
    assert la.structure.state.section != BUILD       # and let go after
