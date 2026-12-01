"""Synthetic dance tracks with a known beat grid, for tests and the demo mode.

Sections: intro (no kick: chords, shaker, claps), groove, breakdown, build, drop.
meter=3 makes a 3/4 track (kick on the ONE, stabs on 2 and 3).
"""
from __future__ import annotations

import numpy as np

CHORDS = [(220.0, 277.2, 329.6), (196.0, 246.9, 293.7), (174.6, 220.0, 261.6), (196.0, 246.9, 329.6)]


def make_track(bpm: float = 128.0, sr: int = 44100, offset: float = 0.37,
               layout=(("groove", 16), ("breakdown", 8), ("build", 8),
                       ("drop", 16), ("groove", 8)), seed: int = 1, meter: int = 4):
    """Returns (samples, sr, info). info has beat times and section starts."""
    rng = np.random.default_rng(seed)
    period = 60.0 / bpm
    bar_len = meter * period
    total_bars = sum(n for _, n in layout)
    dur = offset + total_bars * bar_len + 1.0
    n = int(dur * sr)
    y = np.zeros(n, dtype=np.float32)

    def add(sig, t, gain=1.0):
        i = int(t * sr)
        if i >= n or i < 0:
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
    clap = (rng.standard_normal(len(ts)) * np.exp(-ts * 40)).astype(np.float32)
    clap = np.diff(clap, prepend=0).astype(np.float32)
    tb = np.arange(int(period / 2 * sr)) / sr
    bass = (np.sin(2 * np.pi * 55 * tb) * np.minimum(1, tb * 200) * np.exp(-tb * 4)).astype(np.float32)
    tp = np.arange(int(bar_len * sr)) / sr
    env_p = np.minimum(1, tp * 30) * np.exp(-tp * 0.4)

    def pad(chord):
        return (0.08 * env_p * sum(np.sin(2 * np.pi * f * tp) for f in chord)).astype(np.float32)
    pads = [pad(c) for c in CHORDS]
    tst = np.arange(int(0.15 * sr)) / sr

    def stab(chord):
        return (0.12 * np.exp(-tst * 25) * sum(np.sin(2 * np.pi * 2 * f * tst) for f in chord)).astype(np.float32)
    stabs = [stab(c) for c in CHORDS]

    beat_times = []
    section_starts = []
    bar = 0
    for name, bars in layout:
        section_starts.append((bar, name, offset + bar * bar_len))
        for b in range(bars):
            t_bar = offset + (bar + b) * bar_len
            chord = (bar + b) % len(CHORDS)
            if name in ("intro", "breakdown", "build", "hit"):
                add(pads[chord], t_bar, 0.6)
            if name == "hit" and b == 1:
                add(kick, t_bar, 1.1)                       # one lone kick in a breakdown: not a drop
            if name == "outro":
                add(pads[chord], t_bar, 0.6 * (1 - b / bars))  # winding down, no kick
            if name == "silence":
                continue
            for beat in range(meter):
                t = t_bar + beat * period
                beat_times.append(t)
                if name == "silence":
                    continue
                if name == "outro":
                    add(hat, t + period / 2, 0.12 * (1 - b / bars))
                if name == "intro":
                    add(hat, t + period / 2, 0.12)
                    add(hat, t, 0.06)
                    if meter == 4 and beat in (1, 3):
                        add(clap, t, 0.25)
                    if meter == 3 and beat in (1, 2):
                        add(stabs[chord], t, 0.5)
                if name in ("groove", "drop", "groove_fill"):
                    g = 0.9 if name != "drop" else 1.1
                    fill_bar = name == "groove_fill" and b % 8 == 7      # the kick drops out for a fill
                    if (meter == 4 or beat == 0) and not (fill_bar and beat >= 1):
                        add(kick, t, g)
                    add(hat, t + period / 2, 0.25)
                    if meter == 4:
                        add(bass, t + period / 2, 0.5 if name == "groove" else 0.6)
                        if beat in (1, 3):
                            add(snare, t, 0.35)
                    else:
                        if beat == 0:
                            add(bass, t, 0.5)
                        else:
                            add(stabs[chord], t, 0.6)
                    if beat == 0:
                        add(hat, t, 0.3)   # crash-ish accent on the ONE
                        add(stabs[chord], t, 0.3)
                if name == "build":
                    prog = (b * meter + beat) / (bars * meter)
                    hits = 1 if prog < 0.25 else 2 if prog < 0.5 else 4 if prog < 0.75 else 8
                    for h in range(hits):
                        add(snare, t + h * period / hits, 0.08 + 0.17 * prog)
                    seg = rng.standard_normal(int(period * sr)).astype(np.float32)
                    seg = np.diff(seg, prepend=0).astype(np.float32)
                    add(seg, t, 0.003 + 0.02 * prog)
        bar += bars
    y /= max(1e-6, float(np.abs(y).max())) * 1.1
    return y, sr, {"bpm": bpm, "offset": offset, "beat_times": beat_times,
                   "sections": section_starts, "meter": meter}
