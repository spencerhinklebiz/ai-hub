from ldvj.analysis import BREAKDOWN, BUILD, GROOVE, StructureState
from ldvj.clock import BeatClock
from ldvj.director import Director, Settings


def run_beats(d, clock, struct, beats, t0=0.0):
    out = []
    for b in beats:
        out += d.on_beat(clock.position(b), struct, t0 + clock.time_of_beat(b))
    return out


def test_opener_saves_the_big_stuff(profile):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "opener", Settings(set_minutes=1))
    d.start_set(-1000)                              # end of the set: max ceiling
    st = StructureState(section=GROOVE, energy=1.0)
    acts = run_beats(d, clock, st, range(0, 32 * 4))
    acts += d.on_drop_detected(130, StructureState(section=BUILD, build_bars=16, build_strength=1.0), 0)
    d.request_drop(200, 5)                          # even when asked for a 5
    acts += run_beats(d, clock, StructureState(section=BUILD, build_bars=16), range(132, 204))
    fired = [a.cue for a in acts if a.kind == "on"]
    assert fired
    assert all(c.zone == "core" for c in fired)
    assert max(c.energy for c in fired) <= 3


def test_headliner_arc_and_big_moment_budget(profile):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner", Settings(set_minutes=60))
    d.start_set(0)
    assert d.ceiling(60) == 3                       # first minute
    assert d.ceiling(30 * 60) == 5                  # middle: one big moment available
    d.big_moment_times.append(30 * 60)
    assert d.ceiling(31 * 60) == 4                  # just spent it
    assert d.ceiling(50 * 60) == 5                  # the closing stretch
    d.nudge(-1)
    assert d.ceiling(50 * 60) == 4


def test_called_drop_fires_on_the_beat_with_a_breath_first(profile):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(0)
    d.request_drop(64, 5)
    acts = run_beats(d, clock, StructureState(section=BUILD), range(56, 66))
    on = [(a.beat, a.cue.id) for a in acts if a.kind == "on"]
    assert (63, "lk_blackout") in on and (63, "res_blackout") in on      # the breath: lights and video
    assert (64, "big_look") in on and (64, "lk_blinders") in on and (64, "res_blinder") in on
    # strobe blinder through the last two bars, let go on the drop
    assert (56, "res_strobe") in on and (56, "lk_strobe") in on
    off = [(a.beat, a.cue.id) for a in acts if a.kind == "off"]
    assert (64, "res_strobe") in off
    # the drop was heard right after: no double fire
    assert d.on_drop_detected(64, StructureState(section=BUILD), 0) == []


def test_fake_out_goes_back_to_the_build(profile):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(0)
    st = StructureState(section=BUILD, drop_expected_beat=64, drop_confidence=0.9, build_bars=8)
    acts = run_beats(d, clock, st, range(60, 68))
    whys = [a.why for a in acts if a.kind == "on"]
    assert any("drop on the beat" in w for w in whys)
    assert any("fake-out" in w for w in whys)


def test_copilot_safety_net(profile):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "copilot")
    st = StructureState(section=BUILD)
    # the person fired nothing: the assistant catches the drop
    acts = d.on_drop_detected(64, st, 0)
    assert any(a.cue.has("drop") for a in acts)
    # the person fired their own drop cue: hands off
    d2 = Director(profile, clock, "copilot")
    d2.note_user_cue(profile.cue("chase_drop"), True, 64)
    assert d2.on_drop_detected(64, st, 0) == []
    d3 = Director(profile, clock, "copilot", Settings(copilot_safety="warn"))
    assert d3.on_drop_detected(64, st, 0) == []
    assert d3.alerts


def test_copilot_flags_stale_cues_and_autoculls(profile):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "copilot", Settings(copilot_autocull=True))
    d.note_user_cue(profile.cue("chase_build"), True, 40)
    d.note_user_cue(profile.cue("res_blinder"), True, 40)
    acts = run_beats(d, clock, StructureState(section=GROOVE), range(60, 65))
    culled = {a.cue.id for a in acts if a.kind == "off"}
    assert {"chase_build", "res_blinder"} <= culled
    assert not d.user_open


def test_copilot_countdown(profile):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "copilot")
    d.request_drop(64, None)
    run_beats(d, clock, StructureState(section=BUILD), [61])
    assert d.alerts == ["DROP 1.3"]


def test_breakdown_and_hold(profile):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(0)
    st = StructureState(section=BREAKDOWN)
    acts = d.on_section(BREAKDOWN, 4, clock.position(16), st, 0)
    assert any(a.cue.has("breakdown") for a in acts if a.kind == "on")
    d.steer.hold = True
    assert d.on_section(BUILD, 8, clock.position(32), StructureState(section=BUILD), 0) == []


def test_intro_starts_safe(profile):
    from ldvj.analysis import INTRO
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(-10000)
    acts = run_beats(d, clock, StructureState(section=INTRO, energy=1.0), range(0, 64))
    on = [a.cue for a in acts if a.kind == "on"]
    assert on and all(c.energy <= 2 and c.has("intro") for c in on)


def test_moving_the_one_moves_a_called_drop(profile):
    from ldvj.engine import Engine
    eng = Engine(profile, mode="headliner", dry_run=True)
    eng.command({"cmd": "drop_next"})
    before = eng.director.steer.drop_beat
    eng.command({"cmd": "one_later"})
    assert eng.director.steer.drop_beat == before + 1
    eng.command({"cmd": "one_earlier"})
    eng.command({"cmd": "one_earlier"})
    assert eng.director.steer.drop_beat == before - 1
    eng.command({"cmd": "meter", "value": "3"})
    assert eng.clock.beats_per_bar == 3 and eng.state()["pos"]["beats_per_bar"] == 3
    assert eng.state()["drop"]["countdown"].count(".") == 1


def test_kick_in_on_a_phrase_top_still_brings_the_groove_look(profile):
    # the beat loop refreshes the intro look on the ONE, and the kick is heard ~50 ms later in the same bar
    from ldvj.analysis import INTRO
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(-10000)
    d.on_beat(clock.position(32), StructureState(section=INTRO), 0)
    acts = d.on_section(GROOVE, 8, clock.position(32), StructureState(section=GROOVE, energy=0.8), 0)
    assert any(a.kind == "on" and a.why == "groove back" for a in acts)


def test_music_stopping_eases_the_rig_down_instead_of_killing_it(profile):
    from ldvj.analysis import GROOVE, WAITING, StructureState
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(-10000)
    d._fire_drop(0, StructureState(section=GROOVE, energy=1.0), 0, "drop")
    layers = len(d._layers_on())
    assert layers >= 4
    st = StructureState(section=WAITING)
    first = d.on_section(WAITING, 2, clock.position(8), st, 0)
    assert sum(a.kind == "off" for a in first if "layer" in a.why) == 1    # one layer, not the lot
    bars = 0
    while d._layers_on() or d.winding_to_wait:
        bars += 1
        d.on_beat(clock.position(8 + 4 * bars), st, 0)
        assert bars < 20
    assert bars >= layers - 1                              # a layer a bar
    assert all(c.energy <= 1 for c, _ in d.active.values())  # ending on the calm waiting look


def test_a_new_song_builds_up_instead_of_arriving_at_full(profile):
    from ldvj.analysis import GROOVE, INTRO, StructureState
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(-10000)
    d.on_section(INTRO, 0, clock.position(0), StructureState(section=INTRO, energy=1.0), 0)
    assert len(d._layers_on()) <= 1
    d.on_section(GROOVE, 2, clock.position(8), StructureState(section=GROOVE, energy=1.0), 0)
    assert len(d._layers_on()) <= 2                        # one more as the kick comes in
    assert max(c.energy for c, _ in d.active.values()) <= 3  # first phrase of the song: not the big looks
