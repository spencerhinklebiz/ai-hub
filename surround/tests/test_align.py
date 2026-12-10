import numpy as np
import pytest

from isv_surround.align import AlignRunner, analyse, impulse_response, make_sweep, suggest
from isv_surround.config import DEFAULT_LAYOUT, validate_layout
from isv_surround.engine import Engine
from isv_surround.rig import compute_alignment

SR, N = 48000, 512


def test_sweep_finds_a_known_delay():
    sweep, inv = make_sweep(SR)
    d = 1234
    rec = np.concatenate([np.zeros(d), sweep * 0.3, np.zeros(SR)])
    rec += np.random.default_rng(0).standard_normal(len(rec)) * 1e-3
    a = analyse(impulse_response(rec, inv), SR)
    assert a["arrival_ms"] == pytest.approx(d / SR * 1000, abs=0.05)


def test_auto_align_through_the_engine_with_a_simulated_room():
    """Mic at the reference point. Each speaker's sound reaches it after its
    true distance (plus a fixed interface latency). The measured trims must
    make every surround land precedence_ms after the mains at the mic."""
    lay = validate_layout(DEFAULT_LAYOUT)
    ref = np.array(lay["reference"])
    c = lay["speed_of_sound"]
    loop = 300  # interface round trip, samples
    dist = {s["id"]: np.linalg.norm(np.array(s["pos"]) - ref) for s in lay["speakers"]}
    e = Engine(lay, SR, N, settings={"tempo": {"source": "manual"}})
    e.command({"t": "align_start"})
    hist = np.zeros(SR * 40)
    outs = []
    t = 0
    mic = np.zeros(N)
    while True:
        inp = np.zeros((N, 8), np.float32)
        inp[:, 4] = mic
        out = e.process(inp)
        if e.align is None and t > 0:
            break
        outs.append(out)
        # room: mic hears every output, delayed by distance and attenuated
        nxt = np.zeros(N)
        for s in lay["speakers"]:
            ch = s["out"] - 1
            delay = loop + int(round(dist[s["id"]] / c * SR))
            hist_idx = t + np.arange(N)
            hist[hist_idx + delay] += out[:, ch] / max(dist[s["id"]], 1.0)
        t += N
        mic = hist[t:t + N].copy()
    import time
    for _ in range(100):
        if e.align_status == "done":
            break
        time.sleep(0.05)
    assert e.align_status == "done", e.align_status
    sug = e.align_result["suggested"]
    computed = compute_alignment(dict(lay, speakers=[dict(s, delay_trim_ms=0) for s in lay["speakers"]]))
    t_main = np.mean([dist["mainL"], dist["mainR"]]) / c * 1000
    for s in lay["speakers"]:
        if s["role"] == "ring":
            final = computed[s["id"]]["delay_ms"] + sug[s["id"]]["delay_trim_ms"]
            arrival_at_mic = final + dist[s["id"]] / c * 1000
            assert arrival_at_mic == pytest.approx(t_main + lay["precedence_ms"], abs=0.3)
