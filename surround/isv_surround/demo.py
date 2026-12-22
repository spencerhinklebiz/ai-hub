"""A synthetic 126 BPM track for trying the system with no hardware, and for
tests. 16 bars full, 8 bars breakdown (no kick or bass), then the drop.
Inputs: 1-2 master, 3-4 FX send (the 'vocal' and hats, as a DJ might send)."""
from __future__ import annotations

import numpy as np


class DemoTrack:
    def __init__(self, sr: int = 48000, bpm: float = 126.0, n_in: int = 8, seed: int = 1):
        self.sr, self.bpm, self.n_in = sr, bpm, n_in
        self.t = 0
        self.rng = np.random.default_rng(seed)
        self.spb = 60.0 / bpm * sr

    def block(self, n: int) -> np.ndarray:
        sr = self.sr
        t = self.t + np.arange(n)
        beat = t / self.spb
        bar = beat / 4.0
        section = (bar % 24) < 16  # True = full, False = breakdown
        ph = beat % 1.0
        tb = ph * self.spb / sr  # seconds since beat
        kick = np.sin(2 * np.pi * (45 * tb + 75 * 0.03 * (1 - np.exp(-tb / 0.03)))) * np.exp(-tb / 0.18) * section
        off = (beat + 0.5) % 1.0
        to = off * self.spb / sr
        hats = self.rng.standard_normal(n) * np.exp(-to / 0.025) * 0.25
        hats = np.diff(np.concatenate([[0.0], hats]))
        bass = np.sign(np.sin(2 * np.pi * 55 * t / sr)) * 0.25 * np.exp(-to / 0.2) * section
        secs = t / sr
        pad_l = sum(np.sin(2 * np.pi * f * 1.003 * secs) for f in (220, 277.2, 329.6)) * 0.06
        pad_r = sum(np.sin(2 * np.pi * f * 0.997 * secs + 1.1) for f in (220, 277.2, 329.6)) * 0.06
        vib = 1 + 0.01 * np.sin(2 * np.pi * 5 * secs)
        phrase = ((beat % 8) < 3).astype(float)
        vocal = (np.sin(2 * np.pi * 440 * vib * secs) + 0.4 * np.sin(2 * np.pi * 880 * vib * secs)) * 0.12 * phrase
        L = 0.6 * kick + 0.5 * bass + hats * 0.8 + pad_l + vocal
        R = 0.6 * kick + 0.5 * bass + hats * 1.2 + pad_r + vocal
        out = np.zeros((n, self.n_in), dtype=np.float32)
        out[:, 0], out[:, 1] = L, R
        out[:, 2] = vocal + 0.5 * hats
        out[:, 3] = vocal + 0.5 * hats
        self.t += n
        return out
