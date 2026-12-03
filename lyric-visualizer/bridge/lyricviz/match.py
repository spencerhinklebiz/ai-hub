"""Recognise which prepared track is playing, where in it, and how fast: audio fingerprints, on this computer.

The same idea as song-recognition apps, but only for the tracks you prepared, so it's quick and works offline.
  * Each track is reduced to its loudest points in time and pitch (spectrogram peaks). Pairs of nearby peaks make
    "landmarks": (pitch 1, pitch 2, time gap) plus when it happens in the track.
  * A few seconds of live audio make the same landmarks. Landmarks that match vote for "track X, starting at
    second Y"; the winner with enough votes is the answer.
  * DJs speed tracks up or down. The live landmarks are also tried stretched by -10%..+10%, both with the pitch
    following the speed (like a turntable) and with the pitch kept (key lock), and the best fit gives the speed.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SR = 8000          # fingerprints use 8 kHz audio (the 16 kHz input is halved)
NFFT = 1024
HOP = 256          # 32 ms per frame
FRAME = HOP / SR
FMIN, FMAX = 5, 400  # frequency bins used (40 Hz .. 3.1 kHz)
FAN = 6            # pairs per anchor peak
DT_MAX = 48        # frames (~1.5 s) to look ahead for a pair
F_Q = 2            # frequency quantisation (bins) for hashing; coarse so small speed changes still match
DT_Q = 2           # time-gap quantisation (frames)
RATES = [round(1 + r / 100, 2) for r in range(-10, 11, 2)]  # speeds tried live


def to8k(audio16: np.ndarray) -> np.ndarray:
    a = audio16.astype(np.float32)
    n = len(a) // 2 * 2
    return (a[:n:2] + a[1:n:2]) * 0.5  # cheap halving (the band above 3 kHz isn't used)


def spectrogram(a8: np.ndarray) -> np.ndarray:
    if len(a8) < NFFT:
        return np.zeros((0, NFFT // 2 + 1), dtype=np.float32)
    n = 1 + (len(a8) - NFFT) // HOP
    idx = np.arange(NFFT)[None, :] + HOP * np.arange(n)[:, None]
    frames = a8[idx] * np.hanning(NFFT).astype(np.float32)
    spec = np.abs(np.fft.rfft(frames, axis=1)).astype(np.float32)
    return np.log1p(spec * 50)


def _maxfilter(x: np.ndarray, size: int, axis: int) -> np.ndarray:
    pad = size // 2
    p = np.pad(x, [(pad, pad) if a == axis else (0, 0) for a in range(x.ndim)], mode="constant", constant_values=-np.inf)
    w = np.lib.stride_tricks.sliding_window_view(p, size, axis=axis)
    return w.max(axis=-1)


def peaks(spec: np.ndarray, density=18.0) -> np.ndarray:
    """Local maxima in time and frequency -> array of (frame, bin), about `density` per second."""
    if not len(spec):
        return np.zeros((0, 2), dtype=np.int32)
    s = spec[:, FMIN:FMAX]
    local = _maxfilter(_maxfilter(s, 21, 0), 15, 1)
    cand = (s == local) & (s > np.median(s) + 0.5)
    t, f = np.nonzero(cand)
    if not len(t):
        return np.zeros((0, 2), dtype=np.int32)
    v = s[t, f]
    # keep the strongest per ~1 s block so loud passages don't drown quiet ones
    keep = []
    block = int(1 / FRAME)
    per = max(1, int(density))
    for b in range(0, int(t.max()) + 1, block):
        m = np.nonzero((t >= b) & (t < b + block))[0]
        if len(m):
            keep.extend(m[np.argsort(-v[m])[:per]])
    keep = np.array(sorted(keep, key=lambda i: (t[i], f[i])), dtype=np.int64)
    return np.stack([t[keep], f[keep] + FMIN], axis=1).astype(np.float32)


def landmarks(pk: np.ndarray, rate=1.0, pitch=True):
    """Yield (hash, anchor frame). rate > 1: the live audio runs faster than the track, so live peaks are mapped
    back onto the track's timeline (times x rate; frequencies / rate when the pitch moved with the speed)."""
    if not len(pk):
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.float32)
    t = pk[:, 0] * rate
    f = pk[:, 1] / rate if pitch else pk[:, 1]
    hs, ts = [], []
    n = len(t)
    for i in range(n):
        c = 0
        for j in range(i + 1, n):
            dt = t[j] - t[i]
            if dt <= 0:
                continue
            if dt > DT_MAX:
                break
            h = (int(f[i] // F_Q) << 18) | (int(f[j] // F_Q) << 9) | int(dt // DT_Q)
            hs.append(h)
            ts.append(t[i])
            c += 1
            if c >= FAN:
                break
    return np.array(hs, dtype=np.int64), np.array(ts, dtype=np.float32)


def fingerprint(audio16: np.ndarray):
    pk = peaks(spectrogram(to8k(audio16)))
    return landmarks(pk)


@dataclass
class Match:
    track: str
    pos: float      # seconds into the track at the END of the query audio
    rate: float     # playback speed (1.0 = as prepared)
    votes: int
    score: float    # votes relative to the runner-up (higher = surer)


class Index:
    """Landmark index over the prepared tracks. Saved as one .npz file."""

    def __init__(self):
        self.tracks: list[str] = []
        self.hashes = np.zeros(0, dtype=np.int64)
        self.tid = np.zeros(0, dtype=np.int32)
        self.tt = np.zeros(0, dtype=np.float32)
        self._order = None

    def add(self, track_id: str, audio16: np.ndarray):
        if track_id in self.tracks:
            self.remove(track_id)
        h, t = fingerprint(audio16)
        self.tracks.append(track_id)
        k = len(self.tracks) - 1
        self.hashes = np.concatenate([self.hashes, h])
        self.tid = np.concatenate([self.tid, np.full(len(h), k, dtype=np.int32)])
        self.tt = np.concatenate([self.tt, t])
        self._order = None
        return len(h)

    def remove(self, track_id: str):
        if track_id not in self.tracks:
            return
        k = self.tracks.index(track_id)
        keep = self.tid != k
        self.hashes, self.tid, self.tt = self.hashes[keep], self.tid[keep], self.tt[keep]
        self.tid[self.tid > k] -= 1
        self.tracks.pop(k)
        self._order = None

    def _sorted(self):
        if self._order is None:
            o = np.argsort(self.hashes, kind="stable")
            self._order = (self.hashes[o], self.tid[o], self.tt[o])
        return self._order

    def save(self, path: Path):
        np.savez_compressed(path, tracks=np.array(self.tracks), hashes=self.hashes, tid=self.tid, tt=self.tt)

    @classmethod
    def load(cls, path: Path) -> "Index":
        ix = cls()
        if Path(path).exists():
            d = np.load(path, allow_pickle=False)
            ix.tracks = [str(x) for x in d["tracks"]]
            ix.hashes, ix.tid, ix.tt = d["hashes"], d["tid"], d["tt"]
        return ix

    def query(self, audio16: np.ndarray, rates=None, min_votes=12) -> Match | None:
        """Which track is this audio, and where does it END in that track? None if not sure."""
        if not self.tracks or len(audio16) < 16000 * 2:
            return None
        hs, ht, tt = self._sorted()
        pk = peaks(spectrogram(to8k(audio16)))
        q_end = len(audio16) / 16000 / FRAME
        best = None
        tried = []
        for rate in rates or RATES:
            for pitch in ((True, False) if rate != 1.0 else (True,)):
                qh, qt = landmarks(pk, rate, pitch)
                if not len(qh):
                    continue
                lo = np.searchsorted(hs, qh, "left")
                hi = np.searchsorted(hs, qh, "right")
                cnt = hi - lo
                if not cnt.sum():
                    continue
                rep = np.repeat(np.arange(len(qh)), cnt)
                pos = np.concatenate([np.arange(a, b) for a, b in zip(lo, hi) if b > a])
                trk = ht[pos]
                off = np.round(tt[pos] - qt[rep]).astype(np.int64)  # track frame where the query starts
                key = trk.astype(np.int64) * 10_000_000 + (off + 1_000_000)
                u, c = np.unique(key, return_counts=True)
                # let neighbouring offsets (one frame either side) count together
                order = np.argsort(u)
                u, c = u[order], c[order]
                smooth = c.copy()
                smooth[1:] += np.where(np.diff(u) == 1, c[:-1], 0)
                smooth[:-1] += np.where(np.diff(u) == 1, c[1:], 0)
                i = int(np.argmax(smooth))
                k = int(u[i] // 10_000_000)
                start = int(u[i] % 10_000_000) - 1_000_000
                tried.append((int(smooth[i]), k, start, rate, pitch))
                if best is None or smooth[i] > best[0]:
                    best = (int(smooth[i]), k, start, rate, pitch)
        if not best or best[0] < min_votes:
            return None
        votes, k, start, rate, _ = best
        # runner-up: best score for a different track or a clearly different place
        others = [v for v, kk, st, r, _ in tried if kk != k or abs(st - start) > 30]
        second = max(others) if others else 1
        pos = (start + q_end * rate) * FRAME
        return Match(self.tracks[k], pos, rate, votes, votes / max(second, 1))


class Follower:
    """Keeps a running clock of where we are in the playing track from repeated matches."""

    def __init__(self, index: Index, sure=2.0, lose_after=12.0):
        self.index = index
        self.sure = sure
        self.lose_after = lose_after
        self.track: str | None = None
        self.rate = 1.0
        self.ref_t = 0.0     # monotonic time of the reference point
        self.ref_pos = 0.0   # track position at ref_t
        self.last_ok = 0.0
        self.misses = 0

    def position(self, now=None) -> float | None:
        if not self.track:
            return None
        now = time.monotonic() if now is None else now
        return self.ref_pos + (now - self.ref_t) * self.rate

    def update(self, audio16: np.ndarray, captured_at: float) -> str:
        """audio16: the last few seconds of input; captured_at: monotonic time of its last sample.
        Returns 'locked', 'moved', 'new', 'holding' or 'lost'."""
        rates = None
        if self.track:  # once locked, search near the current speed first (faster)
            rates = sorted({self.rate, round(self.rate - 0.02, 2), round(self.rate + 0.02, 2)})
        m = self.index.query(audio16, rates=rates)
        if (m is None or m.score < self.sure) and self.track:
            m2 = self.index.query(audio16)  # maybe the DJ changed speed a lot, or the track changed
            if m2 and m2.score >= self.sure:
                m = m2
        if m is None or m.score < self.sure:
            if self.track and captured_at - self.last_ok > self.lose_after:
                self.track = None
                return "lost"
            return "holding" if self.track else "lost"
        self.last_ok = captured_at
        if m.track != self.track:
            self.track, self.rate, self.ref_t, self.ref_pos = m.track, m.rate, captured_at, m.pos
            return "new"
        expect = self.position(captured_at)
        jump = m.pos - expect
        if abs(jump) > 0.25:  # DJ jumped, looped or nudged
            self.ref_t, self.ref_pos, self.rate = captured_at, m.pos, m.rate
            return "moved"
        # small drift: ease towards the measurement, and follow speed changes
        self.ref_pos = expect + jump * 0.5
        self.ref_t = captured_at
        self.rate = self.rate * 0.7 + m.rate * 0.3
        return "locked"

