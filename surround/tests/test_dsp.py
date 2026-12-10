import numpy as np

from isv_surround.dsp import Crossover, Decorrelator, DelayLine, Limiter

SR = 48000


def test_delay_tap_and_peek():
    d = DelayLine(SR)
    x = np.arange(512, dtype=float)
    d.write(x)
    assert np.allclose(d.tap(0, 512), x)
    assert np.allclose(d.tap(100, 512)[100:], x[:412])
    d.write(x + 512)
    assert np.allclose(d.peek(512, 512), x + 512)  # peek before the next write, delay = one block


def test_crossover_bands_sum_flat():
    rng = np.random.default_rng(0)
    x = rng.standard_normal(SR)
    xo = Crossover([700, 3500], SR)
    y = sum(xo(x))
    X, Y = np.abs(np.fft.rfft(x)), np.abs(np.fft.rfft(y))
    f = np.fft.rfftfreq(len(x), 1 / SR)
    band = (f > 50) & (f < 18000)
    ratio_db = 20 * np.log10(np.convolve(Y[band], np.ones(200), "same") / np.convolve(X[band], np.ones(200), "same"))
    assert np.max(np.abs(ratio_db[300:-300])) < 0.5


def test_decorrelators_keep_energy_and_differ():
    rng = np.random.default_rng(1)
    x = rng.standard_normal(SR)
    a, b = Decorrelator(SR, 1), Decorrelator(SR, 2)
    ya = np.concatenate([a(x[i:i + 512]) for i in range(0, SR - 512 + 1, 512)])
    yb = np.concatenate([b(x[i:i + 512]) for i in range(0, SR - 512 + 1, 512)])
    assert abs(10 * np.log10(np.mean(ya ** 2) / np.mean(x[:len(ya)] ** 2))) < 1.0
    corr = np.corrcoef(ya, yb)[0, 1]
    assert abs(corr) < 0.5


def test_limiter_ceiling():
    lim = Limiter(0.9)
    for k in range(20):
        y = lim(np.ones(512) * (3.0 if k % 2 else 0.2))
        assert np.max(np.abs(y)) <= 0.9 + 1e-12
