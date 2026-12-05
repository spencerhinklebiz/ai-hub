"""Listening: the streaming transcriber (with a fake speech model) and the live word cards."""
import asyncio

import numpy as np
import pytest

from lyricviz import hear
from lyricviz.livewords import LiveCards, font_for, mask


class FakeModel:
    """Pretends the singer sings `script` (word, start, end), and returns what's inside the audio window,
    leaving out the word still being sung at the very end (like Whisper does)."""

    def __init__(self, script):
        self.script = script
        self.streamer = None

    def transcribe(self, audio, prompt):
        s = self.streamer
        lo, hi = s.offset, s.offset + len(audio) / hear.RATE
        return [(st - lo, en - lo, " " + w, 0.9) for w, st, en in self.script if st >= lo and en <= hi - 0.2]


def run(script, seconds, fast):
    m = FakeModel(script)
    s = hear.Streamer(m, step=0.5, fast=fast)
    m.streamer = s
    out = []
    chunk = np.full(int(hear.RATE * 0.5), 0.1, dtype=np.float32)  # loud enough to count as sound
    for _ in range(int(seconds / 0.5)):
        s.insert(chunk)
        for w in s.process():
            out.append((w.text, round(s.now, 2)))
    return out


SCRIPT = [(w, 1 + i * 0.6, 1.4 + i * 0.6) for i, w in enumerate("lay awake at night wondering how could i".split())]


def test_streamer_confirms_every_word_once_in_order():
    for fast in (True, False):
        out = run(SCRIPT, 12, fast)
        assert [w for w, _ in out] == [w for w, _, _ in SCRIPT]


def test_fast_mode_shows_words_sooner():
    def delays(fast):
        out = dict(run(SCRIPT, 12, fast))
        return [out[w] - en for w, _, en in SCRIPT]
    fast, steady = delays(True), delays(False)
    assert sum(fast) < sum(steady)
    assert max(fast) <= 1.3  # about a second after the word ends, with a half-second step


def test_streamer_skips_quiet_audio():
    s = hear.Streamer(FakeModel(SCRIPT), step=0.5)
    s.engine.streamer = s
    for _ in range(10):
        s.insert(np.zeros(int(hear.RATE * 0.5), dtype=np.float32))
        assert s.process() == []
    assert s.quiet and s.now - s.offset < 2  # quiet audio isn't kept piling up


def test_streamer_window_stays_short():
    script = [("la", 1 + i * 0.5, 1.3 + i * 0.5) for i in range(200)]
    m = FakeModel([(f"w{i}", a, b) for i, (_, a, b) in enumerate(script)])
    s = hear.Streamer(m, step=0.5)
    m.streamer = s
    for _ in range(200):
        s.insert(np.full(int(hear.RATE * 0.5), 0.1, dtype=np.float32))
        s.process()
        assert s.now - s.offset <= s.window + 0.6


def test_loops_and_junk_are_dropped():
    W = hear.Word
    loop = [W(i, i + 0.2, "baby") for i in range(12)]
    assert len(hear.no_loops(loop)) == 4
    assert hear.junk(" Thank you for watching!")
    assert not hear.junk(" I took all the blame")


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


class Heard:
    def __init__(self, text, start):
        self.text, self.start, self.end = text, start, start + 0.3


def test_live_cards_pace_words_and_clear_after_silence():
    clk = Clock()
    lc = LiveCards(now=clk)
    lc.add([Heard("through", 10.0), Heard("all", 10.4), Heard("the", 10.7), Heard("pain", 11.0)])
    seen = []
    for _ in range(60):
        seen += lc.tick()
        clk.t += 0.05
    texts = [ev[1]["words"][-1]["text"] for ev in seen if ev[0] == "card"]
    assert texts == ["through", "all", "the", "pain"]
    clk.t += 3
    assert lc.tick() == [("clear", None)]


def test_live_cards_big_words_and_clean_mode():
    clk = Clock()
    lc = LiveCards(now=clk)
    lc.clean = "mask"
    lc.style = {"fontMode": "pack", "pack": "Street"}
    lc.add([Heard("wondering", 0), Heard("shit", 0.3)])
    clk.t += 1
    cards = [ev[1] for ev in lc.tick() if ev[0] == "card"]
    assert cards[0]["layout"] == "word" and cards[0]["font"] == "Permanent Marker"
    assert cards[-1]["words"][-1]["text"] == "s***"
    assert mask("Fuckin',") == "F*****',"
    assert font_for({"id": 1, "layout": "phrase", "line": 3}, {"fontMode": "single", "font": "Inter"}, []) == "Inter"


def test_hub_listen_messages_reach_ears():
    from lyricviz.hub import Hub

    class FakeEars:
        state = {"type": "hearing", "on": False}

        def __init__(self):
            self.calls = []

        def configure(self, m):
            self.calls.append(("cfg", m.get("mode")))

        async def set_on(self, on, device):
            self.calls.append(("on", on, device))

    hub = Hub()
    hub.ears = FakeEars()
    asyncio.run(hub.from_control({"type": "listen", "on": True, "device": "USB", "mode": "word"}))
    assert hub.ears.calls == [("cfg", "word"), ("on", True, "USB")]


def test_parakeet_words_from_tokens_and_long_audio_in_pieces():
    from types import SimpleNamespace

    from lyricviz import hear, prep

    class FakeModel:
        def recognize(self, audio):
            return SimpleNamespace(tokens=[" W", "onder", "ing", " how", " I"], timestamps=[0.5, 0.6, 0.8, 1.2, 1.6])

    p = hear.Parakeet.__new__(hear.Parakeet)
    p.model = FakeModel()
    words = p.transcribe(np.zeros(hear.RATE * 25, dtype=np.float32), "")
    assert [w[2] for w in words] == [" Wondering", " how", " I"] * 2  # two 20 s pieces
    assert words[0][:2] == (0.5, 1.2) and words[3][0] == pytest.approx(20.5)
    # Parakeet's start times are used as they are; Whisper's are moved back
    assert prep.heard_words(words[:1], early_starts=False)[0][0] == 0.5
    assert prep.heard_words(words[:1], early_starts=True)[0][0] > 0.5
