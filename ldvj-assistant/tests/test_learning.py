"""Knowing where we are in a song, and learning your taste by watching you."""
from pathlib import Path

from ldvj.analysis import BREAKDOWN, BUILD, DROP, GROOVE, StructureState
from ldvj.clock import BeatClock
from ldvj.director import Director
from ldvj.songmap import SongMap
from ldvj.taste import Taste


# ------------------------------------------------------------------ the song map
def _play(m, plan, song=1, start=0):
    bar = start
    places = []
    for sec, n in plan:
        for _ in range(n):
            places.append((bar, sec, m.on_bar(bar, sec, song, True).as_dict()))
            bar += 1
    return bar, places


def test_knows_how_far_into_the_section_and_when_it_probably_changes():
    m = SongMap()
    _, places = _play(m, [("groove", 16), ("breakdown", 16), ("build", 8), ("drop", 16)])
    at = {b: p for b, s, p in places}
    assert at[5]["bar_in_section"] == 5 and at[5]["section"] == "groove"
    assert at[12]["bars_to_change"] == 4                    # a groove most likely runs 16
    assert at[36]["section"] == "build" and at[36]["bars_to_change"] == 4    # builds run 8
    assert at[40]["drops_in_song"] == 1


def test_learns_how_long_sections_and_songs_run():
    m = SongMap()
    bar = 0
    for song in range(1, 6):                                # five songs with 32-bar grooves
        bar, _ = _play(m, [("groove", 32), ("breakdown", 16), ("build", 8), ("drop", 32)], song, bar)
    assert m.next_change("groove", 16)[0] == 16             # it stopped expecting 16-bar grooves
    assert 88 <= m.expected_song_bars() < 96                # moving from the 96-bar guess to the 88 it heard
    p = m.on_bar(bar + 44, "drop", 6, True)
    assert 0 <= p.progress <= 1


def test_song_map_survives_a_restart():
    m = SongMap()
    _play(m, [("groove", 32), ("breakdown", 16)] * 3)
    m2 = SongMap()
    m2.load_json(m.to_json())
    assert m2.length_odds("groove") == m.length_odds("groove")


# ------------------------------------------------------------------ learning you
def _you(profile, clock, d, bars, style, start_bar=0):
    """A simulated LD busking a groove: style picks what's up each 8 bars."""
    st = StructureState(section=GROOVE, energy=0.9, song_active=True, song_number=1)
    for bar in range(start_bar, start_bar + bars):
        if bar % 8 == 0:
            for cue in style(bar):
                d.note_user_cue(cue, True, bar * 4)
        for b in range(bar * 4, bar * 4 + 4):
            d.on_beat(clock.position(b), st, 0)


def test_learn_mode_watches_and_the_director_picks_up_your_habits(profile, tmp_path):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    taste = Taste(tmp_path / "taste.json")
    d.start_learning(taste)
    d.set_mode("learn")
    d.start_set(-10000)
    cue = profile.cue
    # you: washes on party, everything else on baseline, always the deep blue, change every 8 bars
    style = lambda bar: [cue("wash_party"), cue("stage_base"), cue("flood_base"), cue("col_blue")]  # noqa: E731
    _you(profile, clock, d, 128, style)
    assert taste.party_count(GROOVE, 0.9) == 1
    assert taste.cue_weight(GROOVE, "col_blue") > 3 * taste.cue_weight(GROOVE, "col_red")
    assert taste.look_bars(GROOVE) == 8
    p, n = taste.presence(GROOVE, 0.9, "lk_chase")
    assert n >= 32 and p == 0                                # you never run the chases in a groove
    taste.save()

    # a later show, on its own: it now does it your way
    d2 = Director(profile, clock, "headliner")
    d2.start_learning(Taste(tmp_path / "taste.json").load())
    d2.start_set(-10000)
    d2.ctx_section, d2.ctx_energy = GROOVE, 0.9
    assert d2.look_bars() == 8
    for k in range(4):
        d2._look("groove", 4, k * 32, "new phrase")
        party = [g for g in d2.fixture_groups() if g in d2.active and d2.active[g][0].energy >= 3]
        assert len(party) <= 1 and "lk_chase" not in d2.active


def test_the_match_score_climbs_as_it_learns(profile, tmp_path):
    clock = BeatClock(128, anchor=0.0)
    taste = Taste(tmp_path / "taste.json")
    cue = profile.cue
    style = lambda bar: [cue("wash_party"), cue("stage_base"), cue("flood_base"), cue("col_blue")]  # noqa: E731
    scores = []
    for show in range(3):
        taste.new_show()
        d = Director(profile, clock, "headliner", seed=show)
        d.start_learning(taste)
        d.set_mode("learn")
        d.start_set(-10000)
        _you(profile, clock, d, 96, style)
        scores.append(taste.session["agree"] / taste.session["scored"])
    taste.new_show()
    assert scores[-1] > scores[0]
    assert len(taste.d["history"]) == 3
    assert taste.summary()["match_history"][-1]["match"] == round(scores[-1], 3)


def test_old_shows_fade(tmp_path):
    t = Taste(tmp_path / "t.json")
    t.d["cue_pref"] = {"groove": {"a": 10.0}}
    t.new_show()
    assert t.d["cue_pref"]["groove"]["a"] < 10.0


def test_learn_mode_fires_nothing(profile, tmp_path):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_learning(Taste(tmp_path / "t.json"))
    d.set_mode("learn")
    d.start_set(-10000)
    st = StructureState(section=GROOVE, energy=1.0, song_active=True, song_number=1)
    acts = []
    for b in range(0, 128):
        acts += d.on_beat(clock.position(b), st, 0)
    acts += d.on_section(BREAKDOWN, 32, clock.position(128), st, 0)
    acts += d.on_drop_detected(160, StructureState(section=BUILD), 0)
    assert acts == []
    assert d.shadow is not None and d.shadow.active          # it made its own choices, quietly


def test_a_fill_right_before_the_change_it_expects(profile):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(-10000)
    st = StructureState(section=GROOVE, energy=1.0, song_active=True, song_number=1)
    fills = []
    for b in range(0, 16 * 4):
        acts = d.on_beat(clock.position(b), st, 0)
        fills += [(clock.position(b).bar, clock.position(b).beat_in_bar) for a in acts if "fill" in a.why]
    assert (15, 2) in fills                                  # beat 3 of the last bar of a 16-bar groove


def test_engine_in_learn_mode_reports_what_it_learned(profile, tmp_path):
    import json
    import time as _t

    from ldvj.engine import Engine
    eng = Engine(profile, dry_run=True, taste_path=str(tmp_path / "taste.json"))
    eng.command({"cmd": "mode", "mode": "learn"})
    eng.command({"cmd": "fire", "cue": "wash_party"})          # you, clicking a cue on the page
    st = eng.state()
    json.dumps(st)                                             # all of it goes to the page
    d = st["director"]
    assert d["mode"] == "learn" and d["learned"]["changes"] == 1
    assert d["shadow"] is not None and "song" in d
    eng.taste.dirty = True
    eng.save_taste(force=True)
    assert (tmp_path / "taste.json").exists()
    eng.command({"cmd": "mode", "mode": "headliner"})
    assert eng.director.shadow is None
