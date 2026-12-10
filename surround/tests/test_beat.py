import numpy as np

from isv_surround.config import DEFAULT_LAYOUT
from isv_surround.demo import DemoTrack
from isv_surround.engine import Engine

SR, N = 48000, 512


def test_auto_tempo_and_phase_lock_to_the_kick():
    e = Engine(DEFAULT_LAYOUT, SR, N, settings={"tempo": {"source": "auto", "bpm": 110.0}})
    demo = DemoTrack(SR, 126.0)
    beats = []
    t = 0
    for b in range(int(20 * SR / N)):
        e.process(demo.block(N))
        for ev in e.drain_events():
            if ev["type"] == "beat":
                beats.append(t)
        t += N
    assert abs(e.clock.bpm - 126.0) < 0.6
    # kicks play from the mains at (beat sample + engine latency) in output time
    spb = 60 / 126 * SR
    late = [b for b in beats if b > 12 * SR]
    errs = []
    for b in late:
        kick_out = round((b - e.latency) / spb) * spb + e.latency
        errs.append((b - kick_out) / SR * 1000)
    # beat events are reported per block (10.7 ms), so allow one block of slop
    print("beat error ms", np.round(np.median(errs), 1))
    assert np.median(np.abs(errs)) < 12, errs


def test_breakdown_then_drop_detected():
    e = Engine(DEFAULT_LAYOUT, SR, N, settings={"tempo": {"source": "auto"}, "automation": {"on_drop": ["flyby"], "on_breakdown": []}})
    demo = DemoTrack(SR, 126.0)
    kinds = []
    for b in range(int(50 * SR / N)):
        e.process(demo.block(N))
        for ev in e.drain_events():
            if ev["type"] in ("drop", "breakdown") or (ev["type"] == "fx" and "auto" in str(ev.get("state"))):
                kinds.append((ev["type"], b * N / SR))
    names = [k for k, _ in kinds]
    assert "breakdown" in names and "drop" in names
    drop_t = next(t for k, t in kinds if k == "drop")
    assert abs(drop_t - 24 * 4 * 60 / 126) < 2.0  # the drop is at bar 24
    assert "fx" in names  # the fly-by fired automatically on the drop


def test_tap_tempo():
    e = Engine(DEFAULT_LAYOUT, SR, N, settings={"tempo": {"source": "manual", "bpm": 100.0}})
    spb = int(60 / 128 * SR)
    t = 0
    nxt = 0
    for b in range(int(4 * SR / N)):
        if t >= nxt:
            e.command({"t": "tap"})
            nxt += spb
        e.process(np.zeros((N, 8), np.float32))
        t += N
    assert abs(e.clock.bpm - 128) < 2.5
