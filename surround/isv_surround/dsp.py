"""Small DSP building blocks used by the engine. Everything works on numpy
blocks so the audio callback stays vectorised."""
from __future__ import annotations

import numpy as np
from scipy import signal

TWO_PI = 2.0 * np.pi


def db_to_gain(db: float) -> float:
    return float(10.0 ** (db / 20.0))


def gain_to_db(g: float) -> float:
    return float(20.0 * np.log10(max(g, 1e-12)))


class DelayLine:
    """Circular buffer. Write a block, then tap it at any delay.

    tap(D) after write(): sample k of the result is the input from D samples
    before sample k of the block just written (D may be smaller than the block).
    peek(D) before write(): needs D >= block length (feedback loops)."""

    def __init__(self, max_delay: int, channels: int = 0):
        size = 1
        while size < max_delay + 8192:
            size <<= 1
        self.size = size
        self.mask = size - 1
        self.channels = channels
        self.buf = np.zeros((channels, size) if channels else size, dtype=np.float64)
        self.w = 0  # next write position (absolute, wraps with mask)

    def write(self, x: np.ndarray) -> None:
        n = x.shape[-1]
        idx = (self.w + np.arange(n)) & self.mask
        if self.channels:
            self.buf[:, idx] = x
        else:
            self.buf[idx] = x
        self.w = (self.w + n) & self.mask

    def tap(self, delay: float, n: int) -> np.ndarray:
        d = int(round(delay))
        idx = (self.w - n + np.arange(n) - d) & self.mask
        return self.buf[..., idx].copy()

    def peek(self, delay: float, n: int) -> np.ndarray:
        d = max(int(round(delay)), n)
        idx = (self.w + np.arange(n) - d) & self.mask
        return self.buf[..., idx].copy()

    def tap_frac(self, delays: np.ndarray) -> np.ndarray:
        """Per-sample fractional delay (after write). Used for Doppler."""
        n = delays.shape[0]
        pos = (self.w - n + np.arange(n)) - delays
        i0 = np.floor(pos).astype(np.int64)
        frac = pos - i0
        a = self.buf[i0 & self.mask]
        b = self.buf[(i0 + 1) & self.mask]
        return a + (b - a) * frac

    def clear(self) -> None:
        self.buf[...] = 0.0


class SOS:
    """Stateful second-order-sections filter (one or more channels)."""

    def __init__(self, sos: np.ndarray, channels: int = 1):
        self.sos = np.asarray(sos, dtype=np.float64)
        self.channels = channels
        zi = signal.sosfilt_zi(self.sos)
        self.zi = np.zeros((self.sos.shape[0], channels, 2)) if channels > 1 else np.zeros_like(zi)

    def __call__(self, x: np.ndarray) -> np.ndarray:
        if self.channels > 1:
            y, self.zi = signal.sosfilt(self.sos, x, axis=-1, zi=self.zi)
        else:
            y, self.zi = signal.sosfilt(self.sos, x, zi=self.zi)
        return y

    @staticmethod
    def lowpass(fc: float, sr: int, order: int = 2, channels: int = 1) -> "SOS":
        fc = min(max(fc, 10.0), sr * 0.45)
        return SOS(signal.butter(order, fc, "low", fs=sr, output="sos"), channels)

    @staticmethod
    def highpass(fc: float, sr: int, order: int = 2, channels: int = 1) -> "SOS":
        fc = min(max(fc, 10.0), sr * 0.45)
        return SOS(signal.butter(order, fc, "high", fs=sr, output="sos"), channels)

    @staticmethod
    def bandpass(lo: float, hi: float, sr: int, order: int = 2, channels: int = 1) -> "SOS":
        lo = max(lo, 10.0)
        hi = min(max(hi, lo * 1.1), sr * 0.45)
        return SOS(signal.butter(order, [lo, hi], "band", fs=sr, output="sos"), channels)

    @staticmethod
    def lr4(fc: float, sr: int, kind: str, channels: int = 1) -> "SOS":
        """Linkwitz-Riley 4th order: two cascaded 2nd-order Butterworths.
        Low and high outputs sum back flat in magnitude."""
        fc = min(max(fc, 10.0), sr * 0.45)
        s = signal.butter(2, fc, "low" if kind == "low" else "high", fs=sr, output="sos")
        return SOS(np.vstack([s, s]), channels)


class Crossover:
    """Splits a mono signal into N bands with LR4 filters. Bands sum to an
    all-pass version of the input (flat magnitude)."""

    def __init__(self, freqs: list[float], sr: int):
        self.freqs = sorted(freqs)
        self.sr = sr
        self.lows = [SOS.lr4(f, sr, "low") for f in self.freqs]
        self.highs = [SOS.lr4(f, sr, "high") for f in self.freqs]

    def __call__(self, x: np.ndarray) -> list[np.ndarray]:
        bands = []
        rest = x
        for lo, hi in zip(self.lows, self.highs):
            bands.append(lo(rest))
            rest = hi(rest)
        bands.append(rest)
        return bands


class OnePole:
    """y = y + a (x - y). Stateful, vectorised with lfilter."""

    def __init__(self, tau_s: float, sr: int, channels: int = 1):
        self.set_tau(tau_s, sr)
        self.zi = np.zeros((channels, 1)) if channels > 1 else np.zeros(1)
        self.channels = channels

    def set_tau(self, tau_s: float, sr: int) -> None:
        self.a = 1.0 - np.exp(-1.0 / max(tau_s * sr, 1e-6))

    def __call__(self, x: np.ndarray) -> np.ndarray:
        b = [self.a]
        a = [1.0, -(1.0 - self.a)]
        if self.channels > 1:
            y, self.zi = signal.lfilter(b, a, x, axis=-1, zi=self.zi)
        else:
            y, self.zi = signal.lfilter(b, a, x, zi=self.zi)
        return y


class OnePoleLP:
    """First-order low-pass by cutoff frequency (used in feedback paths)."""

    def __init__(self, fc: float, sr: int):
        self.sr = sr
        self.zi = np.zeros(1)
        self.set(fc)

    def set(self, fc: float) -> None:
        fc = min(max(fc, 20.0), self.sr * 0.45)
        self.a = 1.0 - np.exp(-TWO_PI * fc / self.sr)

    def __call__(self, x: np.ndarray) -> np.ndarray:
        y, self.zi = signal.lfilter([self.a], [1.0, -(1.0 - self.a)], x, zi=self.zi)
        return y


class Decorrelator:
    """Velvet-noise decorrelator: a sparse FIR of ~24 random-sign taps over
    ~12 ms with a decaying envelope. Each seed gives a different response, so
    one signal fed to several speakers stops sounding like a single point.
    Cost is a few slices per block, independent of the tap spread."""

    def __init__(self, sr: int, seed: int, taps: int = 24, length_s: float = 0.012, **_):
        rng = np.random.default_rng(seed + 101)
        L = int(sr * length_s)
        d = np.sort(rng.choice(np.arange(1, L), size=taps - 1, replace=False))
        self.d = np.concatenate([[0], d])
        g = rng.choice([-1.0, 1.0], size=taps) * np.exp(-3.0 * self.d / L)
        g[0] = abs(g[0]) * 1.5
        self.g = g / np.sqrt(np.sum(g * g))
        self.maxd = int(self.d.max())
        self.hist = np.zeros(self.maxd)

    def __call__(self, x: np.ndarray) -> np.ndarray:
        n = x.shape[0]
        buf = np.concatenate([self.hist, x])
        y = np.zeros(n)
        m = self.maxd
        for d, g in zip(self.d, self.g):
            y += g * buf[m - d: m - d + n]
        self.hist = buf[-m:]
        return y


class EnvelopeFollower:
    """RMS-style follower on x^2 with a single time constant."""

    def __init__(self, tau_s: float, sr: int):
        self.op = OnePole(tau_s, sr)

    def __call__(self, x: np.ndarray) -> np.ndarray:
        return np.sqrt(np.maximum(self.op(x * x), 0.0))


class TransientSplitter:
    """Splits a signal into its attacks and its tails using a fast and a slow
    envelope. attack + tail == input, sample for sample."""

    def __init__(self, sr: int):
        self.fast = EnvelopeFollower(0.002, sr)
        self.slow = EnvelopeFollower(0.045, sr)
        self.hold = OnePole(0.010, sr)

    def __call__(self, x: np.ndarray, sensitivity: float = 0.6) -> tuple[np.ndarray, np.ndarray]:
        f = self.fast(x)
        s = self.slow(x)
        k = 1.0 + 3.0 * sensitivity
        tg = np.clip((f - s) / (f + 1e-9) * k, 0.0, 1.0)
        tg = np.clip(self.hold(tg) * 1.5, 0.0, 1.0)
        attack = x * tg
        return attack, x - attack


class Limiter:
    """Block peak limiter with a smoothed gain ramp, plus a hard ceiling."""

    def __init__(self, ceiling: float = 0.98, release_s: float = 0.25, sr: int = 48000, block: int = 512):
        self.ceiling = ceiling
        self.g = 1.0
        self.rel = np.exp(-block / (release_s * sr))
        self.reduction_db = 0.0

    def __call__(self, x: np.ndarray) -> np.ndarray:
        peak = float(np.max(np.abs(x))) if x.size else 0.0
        target = 1.0 if peak <= self.ceiling else self.ceiling / peak
        new = target if target < self.g else 1.0 - (1.0 - self.g) * self.rel
        new = min(new, target) if target < 1.0 else new
        ramp = np.linspace(self.g, new, x.shape[-1], endpoint=True)
        self.g = new
        self.reduction_db = -gain_to_db(new)
        return np.clip(x * ramp, -self.ceiling, self.ceiling)


def hadamard(n: int) -> np.ndarray:
    h = np.array([[1.0]])
    while h.shape[0] < n:
        h = np.block([[h, h], [h, -h]])
    return h / np.sqrt(n)
