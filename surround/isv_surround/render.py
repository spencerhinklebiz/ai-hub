"""Offline rendering: run a stereo file (or the demo track) through the engine
and write one multichannel WAV (one channel per output), e.g. to audition in
Ableton on 8 tracks, or to check a setting without the rig."""
from __future__ import annotations

import numpy as np
from scipy.io import wavfile

from .demo import DemoTrack
from .engine import Engine


def load_stereo(path: str, sr: int) -> np.ndarray:
    rate, data = wavfile.read(path)
    if data.dtype.kind == "i":
        data = data.astype(np.float64) / np.iinfo(data.dtype).max
    elif data.dtype.kind == "u":
        data = (data.astype(np.float64) - 128) / 128.0
    if data.ndim == 1:
        data = np.stack([data, data], axis=1)
    if rate != sr:
        from scipy.signal import resample_poly
        from math import gcd
        g = gcd(rate, sr)
        data = resample_poly(data, sr // g, rate // g, axis=0)
    return data[:, :2]


def render(engine: Engine, stereo: np.ndarray | None, seconds: float | None = None, send_from_master: float = 0.0,
           on_block=None) -> np.ndarray:
    sr, n = engine.sr, engine.block
    if stereo is None:
        demo = DemoTrack(sr, n_in=engine.n_in)
        total = int((seconds or 30) * sr)
    else:
        demo = None
        total = stereo.shape[0] if seconds is None else min(stereo.shape[0], int(seconds * sr))
    blocks = total // n
    out = np.zeros((blocks * n, engine.n_out), dtype=np.float32)
    for b in range(blocks):
        if demo is not None:
            inp = demo.block(n)
        else:
            inp = np.zeros((n, engine.n_in), dtype=np.float32)
            seg = stereo[b * n:(b + 1) * n]
            inp[:, 0], inp[:, 1] = seg[:, 0], seg[:, 1]
            inp[:, 2], inp[:, 3] = seg[:, 0] * send_from_master, seg[:, 1] * send_from_master
        if on_block:
            on_block(b, engine)
        out[b * n:(b + 1) * n] = engine.process(inp)
    return out


def write_wav(path: str, data: np.ndarray, sr: int) -> None:
    wavfile.write(path, sr, np.clip(data, -1, 1).astype(np.float32))
