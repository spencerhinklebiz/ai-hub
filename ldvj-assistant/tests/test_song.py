"""Songs as a whole: waiting, intro, phrases that hold, drops that lock the phrase, the outro."""
from conftest import run_live

from ldvj.analysis import analyze_track
from ldvj.clock import BeatClock
from ldvj.director import Director
from ldvj.synth import make_track

P = 60 / 128


def live(profile, layout, offset=0.37, bpm0=120, nudge_at=None, nudge_ms=0):
    y, sr, info = make_track(offset=offset, layout=layout)
    clock = BeatClock(bpm0, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(0, 10)
    if nudge_at is None:
        la, acts, events = run_live(y, sr, clock, d)
        return clock, la, acts, [e for _, e in events], info, y, sr
    cut = int(nudge_at * sr)
    la, acts, events = run_live(y[:cut], sr, clock, d)
    clock.nudge(nudge_ms / 1000)
    # carry on with the same analyzer
    for i in range(cut, len(y), 512):
        la.feed(y[i:i + 512], i / sr)
    return clock, la, acts, [e for _, e in events], info, y, sr


def test_fills_do_not_flip_the_section(profile):
    clock, la, acts, events, *_ = live(profile, (("groove_fill", 32), ("breakdown", 8), ("build", 8), ("drop", 16)))
    sections = [e[1] for e in events if e[0] == "section"]
    # intro -> groove -> breakdown -> build -> drop: each called once, no flip-flopping
    assert sections[:5] == ["intro", "groove", "breakdown", "build", "drop"], sections


def test_song_lifecycle(profile):
    layout = (("silence", 4), ("intro", 8), ("groove", 8), ("breakdown", 8), ("build", 8), ("drop", 8),
              ("groove", 16), ("outro", 8), ("silence", 4), ("groove", 8))
    clock, la, acts, events, *_ = live(profile, layout)
    kinds = [e[0] if e[0] != "section" else e[1] for e in events if e[0] in ("section", "song_start", "song_end")]
    assert kinds[0] == "waiting" or kinds[0] == "song_start"
    assert kinds.count("song_start") == 2 and kinds.count("song_end") == 1
    i_end = kinds.index("song_end")
    assert "end" in kinds[:i_end]                 # the outro was called the end of the song
    assert "waiting" in kinds[i_end:]
    assert kinds[kinds.index("song_start") + 1] == "intro"
    waiting_looks = [a for t, a in acts if a.kind == "on" and a.why == "waiting for a song"]
    assert waiting_looks and all(a.cue.energy == 1 for a in waiting_looks)


def test_phrase_counted_from_the_song_start(profile):
    # silence, then a song that starts on its ONE; no drop to help: the start alone sets the phrase
    clock, la, acts, events, info, y, sr = live(profile, (("silence", 3), ("groove", 24)), offset=0.37)
    assert any(e[0] == "anchored" for e in events)
    song_start = info["offset"] + 3 * 4 * P
    for bar in (4, 9, 16, 21):
        pos = clock.position(round(clock.beat_at(song_start + bar * 4 * P)))
        assert (pos.bar_in_phrase, pos.beat_in_bar) == (bar % 8, 0)


def test_a_drop_locks_in_the_phrase():
    # a 6-bar intro and 4-bar build: counting from the song start would put the drop mid-phrase
    y, sr, info = make_track(layout=(("intro", 6), ("build", 4), ("drop", 16)))
    a = analyze_track(y, sr)
    assert a.drops
    pos = a.clock.position(a.drops[0])
    assert (pos.bar_in_phrase, pos.beat_in_bar) == (0, 0)


def test_a_lone_kick_in_a_breakdown_is_not_a_drop():
    y, sr, _ = make_track(layout=(("groove", 8), ("hit", 8), ("build", 8), ("drop", 8)))
    a = analyze_track(y, sr)
    k = a.clock.position(round(a.clock.beat_at(0.37))).bar
    assert [a.clock.position(d).bar - k for d in a.drops] == [24]


def test_a_nudge_sticks(profile):
    clock, la, *_rest = live(profile, (("groove", 40),), nudge_at=25, nudge_ms=30)
    info = _rest[-3]
    t = info["offset"] + 70 * 4 * P              # well after the nudge
    b = clock.beat_at(t)
    off_ms = (b - round(b)) * P * 1000           # where the music's beat sits on our grid
    assert -40 < off_ms < -20                     # the grid stayed ~30 ms later than the music
    clock.phase_trim = 0.0


def test_source_choice_is_remembered(profile, tmp_path, monkeypatch):
    from ldvj import engine as eng_mod
    monkeypatch.setattr(eng_mod, "SETTINGS", tmp_path / "settings.json")
    e = eng_mod.Engine(profile, dry_run=True)
    e.set_source(3, [3, 4])
    assert eng_mod.load_settings() == {"audio_device": 3, "audio_channels": [3, 4]}
    e2 = eng_mod.Engine(profile, dry_run=True)
    assert (e2.audio_device, e2.audio_channels) == (3, [3, 4])


def test_corrections_hold_for_the_song_and_clear_for_the_next(profile):
    from ldvj.analysis import LiveAnalyzer
    y, sr, info = make_track(offset=0.37, layout=(("groove", 24), ("silence", 4), ("groove", 24)))
    clock = BeatClock(128, anchor=0.0)
    la = LiveAnalyzer(sr, clock)
    half = int((0.37 + 12 * 4 * P) * sr)
    for i in range(0, half, 512):
        la.feed(y[i:i + 512], i / sr)
    # a person says the phrase starts 2 bars later than it thinks, during song 1
    t = 0.37 + 12 * 4 * P + 0.01
    clock.mark_phrase(t + 2 * 4 * P)
    off = clock.phrase_offset
    for i in range(half, int((0.37 + 22 * 4 * P) * sr), 512):
        la.feed(y[i:i + 512], i / sr)
    assert clock.phrase_offset == off and clock.phrase_locked        # held for the rest of the song
    for i in range(int((0.37 + 22 * 4 * P) * sr), len(y), 512):
        la.feed(y[i:i + 512], i / sr)
    song2 = 0.37 + 28 * 4 * P
    pos = clock.position(round(clock.beat_at(song2 + 8 * 4 * P)))
    assert (pos.bar_in_phrase, pos.beat_in_bar) == (0, 0)             # song 2 counted from its own start
