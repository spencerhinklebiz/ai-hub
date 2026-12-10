import numpy as np

from isv_surround.stems import STEMS, StemSplitter

SR = 48000


def run(s, L, R):
    outs = {k: [] for k in STEMS + ("side", "attack", "tail")}
    for i in range(0, len(L) - 511, 512):
        o = s.process(L[i:i + 512], R[i:i + 512])
        for k in outs:
            outs[k].append(o[k])
    return {k: np.concatenate(v) for k, v in outs.items()}


def test_stems_sum_back_to_mid_with_fixed_latency():
    rng = np.random.default_rng(0)
    N = 512 * 120
    L = rng.standard_normal(N) * 0.3
    R = 0.7 * L + rng.standard_normal(N) * 0.1
    s = StemSplitter(SR)
    o = run(s, L, R)
    total = sum(o[k] for k in STEMS)
    mid = 0.5 * (L + R)
    lat = s.latency
    assert lat == 1536
    assert np.max(np.abs(total[lat + 4096:] - mid[4096:len(total) - lat])) < 1e-9
    side = 0.5 * (L - R)
    assert np.allclose(o["side"][lat:], side[:len(o["side"]) - lat])
    assert np.allclose((o["attack"] + o["tail"])[lat:], mid[:len(mid) - lat - (len(mid) - len(o["tail"]))])


def test_clicks_go_to_drums_and_tone_goes_to_tonal():
    N = SR * 3 // 512 * 512
    t = np.arange(N) / SR
    tone = 0.3 * np.sin(2 * np.pi * 1000 * t)
    clicks = np.zeros(N)
    clicks[::SR // 4] = 1.0
    clicks = np.convolve(clicks, np.exp(-np.arange(200) / 30.0), "same") * np.random.default_rng(2).standard_normal(N) * 0.8
    o_clicks = run(StemSplitter(SR), clicks, clicks)
    o_tone = run(StemSplitter(SR), tone, tone * 0.2)  # off-centre so it is not 'vocal'
    e = lambda x: float(np.sum(x[SR // 2:] ** 2))
    perc = e(o_clicks["drums"]) + e(o_clicks["kick"])
    assert perc > 0.6 * sum(e(o_clicks[k]) for k in STEMS)
    assert e(o_tone["tonal"]) > 0.8 * sum(e(o_tone[k]) for k in STEMS)


def test_centred_voice_band_goes_to_vocal():
    N = SR * 3 // 512 * 512
    t = np.arange(N) / SR
    v = 0.3 * np.sin(2 * np.pi * 440 * t) * (1 + 0.3 * np.sin(2 * np.pi * 5 * t))
    o = run(StemSplitter(SR), v, v)
    e = lambda x: float(np.sum(x[SR // 2:] ** 2))
    assert e(o["vocal"]) > 0.7 * sum(e(o[k]) for k in STEMS)
