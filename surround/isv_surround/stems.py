"""Real-time stem splitter (signal processing, no AI model).

Splits a stereo mix into mono streams that sum back to the mid signal:
  kick      percussive energy below ~160 Hz
  bassline  steady energy below ~160 Hz
  drums     percussive energy above ~160 Hz (snares, hats, claps)
  vocal     steady, centre-panned energy in the voice range
  tonal     everything else that is steady (pads, chords, leads)
plus 'side' (the stereo difference), 'attack' and 'tail' (transient split).

The split is rough by design: the full track stays clean on the mains, and
these streams only feed the surround effects, where leftover bleed is buried
under the real mix. Latency is frame - hop samples (1536 at 48 kHz = 32 ms);
every stream is aligned to that latency."""
from __future__ import annotations

import numpy as np

from .dsp import DelayLine, TransientSplitter

STEMS = ("kick", "bassline", "drums", "vocal", "tonal")


class StemSplitter:
    def __init__(self, sr: int = 48000, frame: int = 2048, hop: int = 512):
        self.sr, self.frame, self.hop = sr, frame, hop
        self.latency = frame - hop
        n = np.arange(frame)
        hann = 0.5 - 0.5 * np.cos(2 * np.pi * n / frame)  # periodic
        self.win = np.sqrt(hann)
        wsum = np.zeros(frame)
        for k in range(0, frame, hop):
            wsum += np.roll(hann, k)
        self.norm = 1.0 / float(np.mean(wsum))
        self.inL = np.zeros(frame)
        self.inR = np.zeros(frame)
        self.ola = np.zeros((len(STEMS), frame))
        f = np.fft.rfftfreq(frame, 1.0 / sr)
        self.freqs = f
        self.low = np.clip((190.0 - f) / 60.0, 0.0, 1.0)  # 1 below 130 Hz, 0 above 190 Hz
        self.vband = np.clip((f - 150.0) / 80.0, 0, 1) * np.clip((7000.0 - f) / 2000.0, 0, 1)
        self.H = np.zeros_like(f)
        self.prev_logmag = np.zeros_like(f)
        self.kern = np.ones(9) / 9.0
        self.side_dl = DelayLine(frame * 2)
        self.att_dl = DelayLine(frame * 2)
        self.tail_dl = DelayLine(frame * 2)
        self.ts = TransientSplitter(sr)
        self.vocal_focus = 4.0
        self.flux: list[float] = []      # onset strength per hop
        self.low_energy: list[float] = []  # bass-band energy per hop

    def _hop(self, l: np.ndarray, r: np.ndarray) -> np.ndarray:
        h = self.hop
        self.inL = np.concatenate([self.inL[h:], l])
        self.inR = np.concatenate([self.inR[h:], r])
        L = np.fft.rfft(self.inL * self.win)
        R = np.fft.rfft(self.inR * self.win)
        M = 0.5 * (L + R)
        mag = np.abs(M)
        excess = np.maximum(mag - 1.3 * self.H, 0.0)
        P = np.convolve(excess, self.kern, mode="same")
        a = np.where(mag > self.H, 0.04, 0.35)
        self.H += a * (mag - self.H)
        mp = np.clip(P * P / (P * P + self.H * self.H + 1e-12), 0.0, 1.0)
        pl = np.abs(L) ** 2 + np.abs(R) ** 2
        sim = np.clip(2.0 * np.real(L * np.conj(R)) / (pl + 1e-12), 0.0, 1.0)
        vm = sim ** self.vocal_focus * self.vband * (1.0 - mp)
        low = self.low
        masks = np.stack([low * mp, low * (1 - mp), (1 - low) * mp, (1 - low) * vm, (1 - low) * (1 - mp - vm)])
        frames = np.fft.irfft(masks * M[None, :], n=self.frame, axis=1) * self.win[None, :] * self.norm
        self.ola += frames
        out = self.ola[:, :h].copy()
        self.ola = np.concatenate([self.ola[:, h:], np.zeros((len(STEMS), h))], axis=1)
        logmag = np.log1p(mag * 10.0)
        diff = np.maximum(logmag - self.prev_logmag, 0.0)
        self.prev_logmag = logmag
        # Kick-weighted onset strength: the low band counts as much as the rest
        # together, so off-beat hats do not pull the beat clock onto the off-beat.
        lo_bins = self.low > 0.5
        lo_flux = float(np.mean(diff[lo_bins])) if np.any(lo_bins) else 0.0
        hi_flux = float(np.mean(diff[~lo_bins]))
        self.flux.append(3.0 * lo_flux + hi_flux)
        self.low_energy.append(float(np.sum((mag * low) ** 2)))
        return out

    def process(self, l: np.ndarray, r: np.ndarray, sensitivity: float = 0.6) -> dict:
        n = l.shape[0]
        assert n % self.hop == 0, "block size must be a multiple of the hop"
        parts = [self._hop(l[i:i + self.hop], r[i:i + self.hop]) for i in range(0, n, self.hop)]
        st = np.concatenate(parts, axis=1)
        out = {name: st[i] for i, name in enumerate(STEMS)}
        mid = 0.5 * (l + r)
        side = 0.5 * (l - r)
        att, tail = self.ts(mid, sensitivity)
        for dl, x, name in ((self.side_dl, side, "side"), (self.att_dl, att, "attack"), (self.tail_dl, tail, "tail")):
            dl.write(x)
            out[name] = dl.tap(self.latency, n)
        out["bass"] = out["kick"] + out["bassline"]
        return out

    def take_features(self) -> tuple[list[float], list[float]]:
        f, e = self.flux, self.low_energy
        self.flux, self.low_energy = [], []
        return f, e
