"""Synthetic dance tracks with a known beat grid, for tests and the demo mode."""
from __future__ import annotations

import numpy as np


def make_track(bpm: float = 128.0, sr: int = 44100, offset: float = 0.37,
               layout=(("groove", 16), ("breakdown", 8), ("build", 8),
                       ("drop", 16), ("groove", 8)), seed: int = 1):
    """Returns (samples, sr, info). info has beat times and section starts."""
    rng = np.random.default_rng(seed)
    period = 60.0 / bpm
    total_bars = sum(n for _, n in layout)
    dur = offset + total_bars * 4 * period + 1.0
    n = int(dur * sr)
    y = np.zeros(n, dtype=np.float32)

    def add(sig, t, gain=1.0):
        i = int(t * sr)
        if i >= n:
            return
        j = min(n, i + len(sig))
        y[i:j] += gain * sig[: j - i]

    tk = np.arange(int(0.25 * sr)) / sr
    kick = (np.sin(2 * np.pi * (50 + 100 * np.exp(-tk * 30)) * tk) * np.exp(-tk * 9)).astype(np.float32)
    th = np.arange(int(0.05 * sr)) / sr
    hat = (rng.standard_normal(len(th)) * np.exp(-th * 80)).astype(np.float32)
    hat = np.diff(hat, prepend=0).astype(np.float32)
    ts = np.arange(int(0.12 * sr)) / sr
    snare = (rng.standard_normal(len(ts)) * np.exp(-ts * 30) * 0.6
             + np.sin(2 * np.pi * 190 * ts) * np.exp(-ts * 20) * 0.4).astype(np.float32)
    tb = np.arange(int(period / 2 * sr)) / sr
    bass = (np.sin(2 * np.pi * 55 * tb) * np.minimum(1, tb * 200) * np.exp(-tb * 4)).astype(np.float32)
    tp = np.arange(int(4 * period * sr)) / sr
    pad = (0.08 * (np.sin(2 * np.pi * 220 * tp) + np.sin(2 * np.pi * 277 * tp)
                   + np.sin(2 * np.pi * 330 * tp))).astype(np.float32)

    beat_times = []
    section_starts = []
    bar = 0
    for name, bars in layout:
        section_starts.append((bar, name, offset + bar * 4 * period))
        for b in range(bars):
            t_bar = offset + (bar + b) * 4 * period
            if name in ("breakdown", "build"):
                add(pad, t_bar, 0.6)
            for beat in range(4):
                t = t_bar + beat * period
                beat_times.append(t)
                if name in ("groove", "drop"):
                    add(kick, t, 0.9 if name == "groove" else 1.1)
                    add(hat, t + period / 2, 0.25)
                    add(bass, t + period / 2, 0.5 if name == "groove" else 0.6)
                    if beat in (1, 3):
                        add(snare, t, 0.35)
                    if beat == 0:
                        add(hat, t, 0.3)   # crash-ish accent on the ONE
                if name == "build":
                    prog = (b * 4 + beat) / (bars * 4)
                    hits = 1 if prog < 0.25 else 2 if prog < 0.5 else 4 if prog < 0.75 else 8
                    for h in range(hits):
                        add(snare, t + h * period / hits, 0.08 + 0.17 * prog)
                    seg = rng.standard_normal(int(period * sr)).astype(np.float32)
                    seg = np.diff(seg, prepend=0).astype(np.float32)
                    add(seg, t, 0.003 + 0.02 * prog)
        bar += bars
    y /= max(1e-6, float(np.abs(y).max())) * 1.1
    return y, sr, {"bpm": bpm, "offset": offset, "beat_times": beat_times,
                   "sections": section_starts}
