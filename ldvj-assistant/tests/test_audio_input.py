"""Opening the live audio input, against a stand-in sounddevice with the real InputStream signature
(this machine has no PortAudio, which is how a bad argument slipped through before)."""
import sys
import time
import types

import numpy as np


class _FakeSD(types.ModuleType):
    def __init__(self, channels=4, bad_rates=()):
        super().__init__("sounddevice")
        self.opened = []
        self.channels, self.bad_rates = channels, set(bad_rates)
        sd = self

        class InputStream:
            # the real signature: no `mapping` here (only sd.rec/sd.play take it)
            def __init__(self, samplerate=None, blocksize=None, device=None, channels=None, dtype=None,
                         latency=None, extra_settings=None, callback=None, finished_callback=None,
                         clip_off=None, dither_off=None, never_drop_input=None,
                         prime_output_buffers_using_stream_callback=None):
                if samplerate in sd.bad_rates:
                    raise RuntimeError("Invalid sample rate")
                self.kw = {"samplerate": samplerate, "channels": channels, "device": device}
                self.callback = callback
                sd.opened.append(self)

            def start(self):
                pass

            def stop(self):
                pass

            def close(self):
                pass
        self.InputStream = InputStream

    def query_devices(self, dev=None, kind=None):
        d = {"name": "Interface", "max_input_channels": self.channels, "default_samplerate": 96000.0}
        return d if kind else [d]


def _engine(profile, monkeypatch, sd, channels=None):
    from ldvj.engine import Engine
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    eng = Engine(profile, dry_run=True)
    eng.audio_channels = channels
    eng._start_audio()
    return eng


def test_opens_and_keeps_only_the_chosen_channels(profile, monkeypatch):
    sd = _FakeSD(channels=8)
    eng = _engine(profile, monkeypatch, sd, channels=[3, 4])
    assert eng.audio_status.startswith("listening: Interface (in 3+4) @ 96000 Hz"), eng.audio_status
    st = sd.opened[-1]
    assert st.kw["channels"] == 4                      # enough to reach input 4
    block = np.zeros((512, 4), dtype=np.float32)
    block[:, 2], block[:, 3] = 0.5, -0.25              # inputs 3 and 4
    st.callback(block, 512, None, None)
    got, _ = eng.q.get_nowait()
    assert got.shape == (512, 2) and got[0, 0] == 0.5 and got[0, 1] == -0.25


def test_mono_input_and_a_sample_rate_that_wont_open(profile, monkeypatch):
    sd = _FakeSD(channels=1, bad_rates={96000})
    eng = _engine(profile, monkeypatch, sd)
    assert eng.audio_status.endswith("@ 48000 Hz") and sd.opened[-1].kw["channels"] == 1
    assert eng.analyzer.sr == 48000


def test_pure_silence_says_check_the_mic_permission(profile, monkeypatch):
    sd = _FakeSD(channels=2)
    eng = _engine(profile, monkeypatch, sd)
    sd.opened[-1].callback(np.zeros((512, 2), dtype=np.float32), 512, None, None)
    eng._audio_started = time.monotonic() - 10
    assert "Microphone" in eng._audio_hint()
    sd.opened[-1].callback(np.full((512, 2), 0.01, dtype=np.float32), 512, None, None)
    assert "Microphone" not in eng._audio_hint()
