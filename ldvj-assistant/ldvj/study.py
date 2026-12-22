"""Studying a whole song: its beat grid, its sections, where the drops land, and a fingerprint.

The live tracker has to decide while the music plays. Here the whole file is in hand, so this
looks at it all at once:

  features   the same sound measurements the live analyser makes, computed in batches
  grid       tempo and beat phase from the whole song, then which beat is the ONE
  sections   bars grouped by how full they sound (low end, highs, level), with cuts that favour
             8- and 4-bar blocks. Labels come from the shape: a full section after a thin one is
             a drop, thin ones between full ones are breakdowns, a rise into a drop is a build
  prints     64 bits per beat describing the pitches that stand out, for recognising the song live
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .analysis import (FeatureExtractor, HOP, SEMI_BANDS, WIN, _interp, _refine_bpm, best_kick_shift,
                       onset_signal, tempo_curve, tempo_prior)

EPS = 1e-12


@dataclass
class Features:
    """One row per frame, the same measurements as analysis.Frame."""
    sr: int
    t0: float                 # time of the first frame's centre
    flux: np.ndarray
    low_flux: np.ndarray
    low_db: np.ndarray
    high_db: np.ndarray
    rms_db: np.ndarray
    chroma: np.ndarray        # n x 12
    semis: np.ndarray         # n x SEMI_BANDS: level of each semitone from G#4 up, for the prints
    duration: float = 0.0

    @property
    def fps(self) -> float:
        return self.sr / HOP

    def __len__(self) -> int:
        return len(self.flux)


def batch_features(y: np.ndarray, sr: int, chunk: int = 1024) -> Features:
    """FeatureExtractor.feed() for a whole file at once (about five times faster)."""
    fx = FeatureExtractor(sr)
    y = np.asarray(y, dtype=np.float32)
    n = max(0, (len(y) - WIN) // HOP + 1)
    fr = np.lib.stride_tricks.sliding_window_view(y, WIN)[::HOP][:n] if n else np.zeros((0, WIN), np.float32)
    out = {k: np.zeros(n, np.float32) for k in ("flux", "low_flux", "low_db", "high_db", "rms_db")}
    chroma = np.zeros((n, 12), np.float32)
    semis = np.zeros((n, SEMI_BANDS), np.float32)
    pcs = np.zeros((len(fx.pc), 12), np.float32)
    pcs[np.arange(len(fx.pc)), fx.pc] = 1.0
    prev = None
    for i in range(0, n, chunk):
        seg = fr[i:i + chunk]
        mag = np.abs(np.fft.rfft(seg * fx.window, axis=1)).astype(np.float32)
        lg = np.log1p(100.0 * mag)
        d = np.diff(lg, axis=0, prepend=lg[:1] if prev is None else prev)
        prev = lg[-1:]
        np.maximum(d, 0.0, out=d)
        p = mag ** 2
        j = slice(i, i + len(seg))
        out["flux"][j] = d.sum(axis=1)
        out["low_flux"][j] = d[:, fx.low].sum(axis=1)
        out["low_db"][j] = 10 * np.log10(p[:, fx.low].mean(axis=1) + EPS)
        out["high_db"][j] = 10 * np.log10(p[:, fx.high].mean(axis=1) + EPS)
        out["rms_db"][j] = 10 * np.log10(np.mean(seg ** 2, axis=1) + EPS)
        chroma[j] = mag[:, fx.tonal] @ pcs
        semis[j] = fx.semitones(p)
    return Features(sr=sr, t0=(WIN / 2) / sr, chroma=chroma, semis=semis, duration=len(y) / sr, **out)


# ---------------------------------------------------------------------------
# the beat grid
# ---------------------------------------------------------------------------

@dataclass
class Grid:
    bpm: float
    first_beat: float         # seconds: beat 0
    downbeat: int = 0         # which beat (0..meter-1) is the first ONE
    meter: int = 4
    steady: float = 1.0       # 0..1: how well one fixed tempo fits the whole song
    one_conf: float = 0.0     # how clearly the ONE won

    @property
    def period(self) -> float:
        return 60.0 / self.bpm

    def n_beats(self, duration: float) -> int:
        return max(0, int((duration - self.first_beat) / self.period))


def _straightness(env: np.ndarray, fps: float, bpm: float) -> tuple[float, float]:
    """(how much more lands on quarters of the beat than on thirds, the tempo fine-tuned).
    At the true tempo hits sit on the quarters; at a 3:2 or 4:3 relative they sit on the thirds."""
    n = int(30 * fps)
    vals, tuned = [], []
    for a in range(0, max(1, len(env) - n // 2), n):
        seg = env[a:a + n]
        if len(seg) < fps * 8 or seg.max() <= 0:
            continue
        best = (0.0, bpm, None)
        for c in bpm * np.linspace(0.996, 1.004, 9):
            bins = np.floor((np.arange(len(seg)) * c / (60.0 * fps) % 1.0) * 24).astype(int)
            fold = np.bincount(bins, weights=seg, minlength=24) / np.maximum(np.bincount(bins, minlength=24), 1)
            if fold.max() > best[0]:
                best = (float(fold.max()), c, fold)
        fold = best[2]
        if fold is None:
            continue
        near = np.maximum(np.maximum(fold, np.roll(fold, 1)), np.roll(fold, -1))
        k = int(np.argmax(fold))
        quarters = (near[(k + 6) % 24] + near[(k + 18) % 24]) / 2 + near[(k + 12) % 24]
        thirds = near[(k + 8) % 24] + near[(k + 16) % 24]
        vals.append((quarters - thirds) / (fold.max() + 1e-9))
        tuned.append(best[1])
    return (float(np.mean(vals)), float(np.median(tuned))) if vals else (0.0, bpm)


def untangle_tempo(env: np.ndarray, fps: float, bpm: float, bpms: np.ndarray, repeats: np.ndarray) -> float:
    """3:2 and 4:3 mix-ups. Move to a related tempo only when hits fall on thirds of this beat and
    on quarters of the other one, and the music repeats at that tempo too (it doesn't in a song
    that really swings in triplets)."""
    here, _ = _straightness(env, fps, bpm)
    if here >= 0.1:
        return bpm

    def rep(c):
        near = (bpms > c * 0.99) & (bpms < c * 1.01)
        return float(repeats[near].max()) if near.any() else 0.0
    best, top = bpm, -9.0
    for r in (1.5, 2 / 3, 4 / 3, 0.75):
        if 70 <= bpm * r <= 185 and rep(bpm * r) >= 0.6 * rep(bpm):
            fit, c = _straightness(env, fps, bpm * r)
            if fit > here + 0.25 and fit + rep(bpm * r) / max(rep(bpm), 1e-9) > top:
                best, top = c, fit + rep(bpm * r) / max(rep(bpm), 1e-9)
    return best


def find_tempo(env: np.ndarray, low_pow: np.ndarray, fps: float, center_bpm: float = 128.0) -> float:
    """The tempo most of the song agrees on. Every 48 s stretch votes, so a beatless intro or
    breakdown can't decide it on its own."""
    win, hop = int(48 * fps), int(24 * fps)
    total = None
    for a in range(0, max(1, len(env) - win // 2), hop):
        seg = env[a:a + win]
        if len(seg) < fps * 8 or not seg.any():
            continue
        bpms, score = tempo_curve(seg, fps)
        total = score if total is None else total + score
    if total is None or not total.any():
        return 0.0
    bpm = float(bpms[int(np.argmax(total * tempo_prior(bpms, center_bpm)))])
    return _refine_bpm(env, fps, untangle_tempo(env, fps, bpm, bpms, total))


def find_beats(env: np.ndarray, low_pow: np.ndarray, fps: float, t0: float, bpm: float) -> tuple[float, float]:
    """(time of the first beat, how steady one tempo fits, 0..1)."""
    period = 60.0 * fps / bpm
    phases = np.arange(0.0, period, 0.25)
    k = np.arange(int((len(env) - 1) / period))
    idx = phases[:, None] + k[None, :] * period
    on = _interp(env, idx.ravel()).reshape(idx.shape)
    ph = phases[int(np.argmax(on.sum(axis=1)))]
    # steadiness: does each 32-beat stretch on its own want the same phase (or its offbeat)?
    votes = []
    for a in range(0, len(k) - 15, 32):
        s = on[:, a:a + 32].sum(axis=1)
        if s.max() > 1.5 * s.mean():                       # a stretch with a clear beat
            off = (phases[int(np.argmax(s))] - ph + period / 2) % period - period / 2
            votes.append(min(abs(off), abs(abs(off) - period / 2)) / fps < 0.03)
    ph = (ph + best_kick_shift(low_pow, ph + k * period, period, env)) % period
    first = t0 + ph / fps
    if first - period / fps > -0.08:
        first -= period / fps                              # a song cut right on its first beat
    return first, float(np.mean(votes)) if votes else 0.0


@dataclass
class BeatTable:
    """One row per beat of the grid."""
    low: np.ndarray           # dB
    high: np.ndarray
    rms: np.ndarray
    flux: np.ndarray          # dB: how busy the rhythm is
    chroma: np.ndarray        # n x 12, unit length
    half: np.ndarray          # n x 2 x SEMI_BANDS: semitone levels in each half beat
    hit: np.ndarray           # how hard something lands right on the beat

    def __len__(self) -> int:
        return len(self.low)


def beat_table(F: Features, grid: Grid) -> BeatTable:
    n = grid.n_beats(F.duration)
    t = F.t0 + np.arange(len(F)) / F.fps
    cuts = np.searchsorted(t, grid.first_beat + np.arange(2 * n + 1) * grid.period / 2)

    def per_half(x):
        x = np.asarray(x, dtype=np.float64)
        x = x[:, None] if x.ndim == 1 else x
        c = np.vstack([np.zeros((1, x.shape[1])), np.cumsum(x, axis=0)])
        return (c[cuts[1:]] - c[cuts[:-1]]) / np.maximum(np.diff(cuts), 1)[:, None]

    def per_beat(x):
        return per_half(x).reshape(n, 2, -1).mean(axis=1)
    ch = per_beat(F.chroma)
    ch = ch / (np.linalg.norm(ch, axis=1, keepdims=True) + 1e-9)
    at = np.searchsorted(t, grid.first_beat + np.arange(n) * grid.period)
    near = np.stack([np.take(F.flux, np.clip(at + k, 0, max(len(F) - 1, 0))) for k in range(-4, 7)])
    return BeatTable(low=per_beat(F.low_db)[:, 0], high=per_beat(F.high_db)[:, 0], rms=per_beat(F.rms_db)[:, 0],
                     flux=10 * np.log10(per_beat(F.flux)[:, 0] + 1e-6), chroma=ch,
                     half=per_half(F.semis).reshape(n, 2, -1).astype(np.float32),
                     hit=np.log1p(near.max(axis=0)) if n else np.zeros(0))


def squash(db: np.ndarray) -> np.ndarray:
    """dB below the loud parts -> 0..1. A step near the top counts; one down in the quiet doesn't."""
    return 10 ** (np.clip(db, -40, 3) / 40)


def below_top(db: np.ndarray, q: float = 92) -> np.ndarray:
    return db - np.percentile(db, q)


def _edges(X: np.ndarray, w: int, floor: float = 0.08) -> np.ndarray:
    """Beats where the sound changes for good: the w beats after differ from the w before, more
    than at any beat close by."""
    n = len(X)
    out = np.zeros(n)
    if n <= 2 * w:
        return out
    c = np.vstack([np.zeros((1, X.shape[1])), np.cumsum(X, axis=0)])
    i = np.arange(w, n - w)
    d = np.zeros(n)
    d[i] = np.linalg.norm((c[i + w] - c[i]) - (c[i] - c[i - w]), axis=1) / w
    padded = np.pad(d, 6)
    peak = np.lib.stride_tricks.sliding_window_view(padded, 13).max(axis=1)
    at = (d >= peak) & (d > floor)
    out[at] = d[at] ** 2
    return out


def one_evidence(T: BeatTable) -> dict[str, np.ndarray]:
    """Per beat, how much it feels like the ONE of a bar: a new chord arriving, the low end coming
    in, the level or the sound changing for good (sections start on a ONE)."""
    n = len(T)
    if n < 4:
        return {}
    c = T.chroma
    harm = np.zeros(n)
    # new against both one and two beats back: a snare on 2 and 4 is new only against one of them
    harm[2:] = np.minimum(np.maximum(c[2:] - c[1:-1], 0).sum(axis=1), np.maximum(c[2:] - c[:-2], 0).sum(axis=1))
    dlow = np.maximum(np.diff(np.maximum(T.low, T.low.max() - 40), prepend=T.low[0]), 0)
    level = np.c_[squash(below_top(T.low)), 0.6 * squash(below_top(T.high)), 1.3 * squash(below_top(T.rms))]
    sound = T.half.mean(axis=1)
    sound = 0.5 * (sound - sound.mean(axis=1, keepdims=True))
    ev = {"harm": harm, "dlow": dlow}
    ev |= {f"level{w}": _edges(level, w) for w in (4, 8, 16)}
    ev |= {f"sound{w}": _edges(sound, w) for w in (8, 16)}
    return ev


START_WEIGHT = 1.2      # a file's first sound is nearly always beat 1, but strong evidence elsewhere wins


def find_one(T: BeatTable, start_beat: float | None, meter: str | int = "auto") -> tuple[int, int, float]:
    """(which beat is the ONE, beats per bar, how clearly it won 0..1)."""
    ev = one_evidence(T)

    def fold(m):
        tot = np.zeros(m)
        for v in ev.values():
            f = np.array([v[k::m].mean() for k in range(m)])
            if f.sum() > 0:
                tot += f / f.sum()
        return tot
    if not ev:
        return 0, 4, 0.0
    m = int(meter) if meter in (3, 4, "3", "4") else 4
    if meter == "auto":
        # a waltz shows in the chords and the bass at once; anything less is 4/4
        def contrast(v, k):
            f = np.array([v[i::k].mean() for i in range(k)])
            return float((f.max() - f.mean()) / (f.mean() + 1e-9))
        if all(contrast(ev[k], 3) > max(0.3, 1.5 * contrast(ev[k], 4)) for k in ("harm", "dlow")):
            m = 3
    tot = fold(m)
    if start_beat is not None:
        tot[int(round(start_beat)) % m] += START_WEIGHT
    order = np.sort(tot)
    return int(np.argmax(tot)), m, float((order[-1] - order[-2]) / max(tot.sum(), 1e-9))


def find_grid(F: Features, center_bpm: float = 128.0) -> Grid:
    env = onset_signal(F.flux, F.low_flux)
    low_pow = 10 ** (np.asarray(F.low_db, dtype=np.float64) / 10)
    bpm = find_tempo(env, low_pow, F.fps, center_bpm)
    if bpm <= 0:
        return Grid(center_bpm, F.t0, steady=0.0)
    first, steady = find_beats(env, low_pow, F.fps, F.t0, bpm)
    grid = Grid(round(bpm, 2), first, steady=steady)
    loud = np.flatnonzero(F.rms_db > -50.0)
    # (the first window that hears it ends with it: the sound starts about one window in)
    start = (loud[0] * HOP + WIN * 0.75) / F.sr if len(loud) else 0.0
    grid.downbeat, grid.meter, grid.one_conf = find_one(beat_table(F, grid), (start - first) / grid.period)
    return grid


# ---------------------------------------------------------------------------
# sections
# ---------------------------------------------------------------------------

@dataclass
class Section:
    start: int                # bars from the song's first ONE
    end: int
    name: str                 # intro / groove / breakdown / build / drop / end
    low: float = 0.0          # dB below the song's loud parts
    high: float = 0.0
    level: float = 0.0
    size: int = 0             # drops only: 1-5, how big next to the rest of the song

    @property
    def bars(self) -> int:
        return self.end - self.start


FULL_LOW, FULL_LEVEL = -7.0, -5.0     # dB below the loud parts that still count as the full mix
CUT_COST = 0.33                       # how different two stretches must be to be two sections


def bar_levels(T: BeatTable, grid: Grid) -> dict[str, np.ndarray]:
    """Low end, highs and level of every whole bar, in dB below the song's loud parts."""
    m, d = grid.meter, grid.downbeat
    n = max(0, (len(T) - d) // m)
    out = {k: getattr(T, k)[d:d + n * m].reshape(n, m).mean(axis=1) for k in ("low", "high", "rms", "flux")}
    if n:
        for k in ("low", "high", "rms"):
            out[k] = below_top(out[k])
    return out


def _length_cost(n: int) -> float:
    """Sections run in 8s, then 4s; an odd length needs a good reason."""
    if n % 8 == 0:
        return 0.0
    return 0.35 if n % 4 == 0 else 0.7 if n % 2 == 0 else 1.0


def cut_points(L: dict[str, np.ndarray], cut_cost: float = CUT_COST) -> list[int]:
    """Where one section ends and the next begins: the split that explains the bars best with the
    fewest cuts (dynamic programming over every possible split)."""
    n = len(L["low"])
    if n < 2:
        return [0, n]
    X = np.c_[squash(L["low"]), 0.6 * squash(L["high"]), 1.3 * squash(L["rms"])]
    if n > 8:                         # a one-bar fill isn't a section
        pad = np.pad(X, ((2, 2), (0, 0)), mode="edge")
        around = np.median(np.lib.stride_tricks.sliding_window_view(pad, 5, axis=0), axis=-1)
        X = 0.35 * X + 0.65 * around
    c1 = np.vstack([np.zeros((1, 3)), np.cumsum(X, axis=0)])
    c2 = np.r_[0.0, np.cumsum((X ** 2).sum(axis=1))]
    length = np.array([_length_cost(k) + (1.5 if k < 4 else 0.35 if k < 8 else 0.0) for k in range(n + 1)])
    best, prev = np.full(n + 1, np.inf), np.zeros(n + 1, int)
    best[0] = 0.0
    for j in range(1, n + 1):
        i = np.arange(j)
        spread = c2[j] - c2[i] - ((c1[j] - c1[i]) ** 2).sum(axis=1) / (j - i)
        odd = length[j - i].copy()
        odd[0] *= 0.4                 # the first section may start mid-phrase, and the last may just stop
        if j == n:
            odd *= 0.3
        tot = best[i] + spread + cut_cost * (1 + odd)
        prev[j] = int(np.argmin(tot))
        best[j] = tot[prev[j]]
    cuts = [n]
    while cuts[-1] > 0:
        cuts.append(int(prev[cuts[-1]]))
    return cuts[::-1]


def _rise(L: dict[str, np.ndarray], a: int, b: int) -> int:
    """How many bars at the end of a..b climb like a build (0 = none do)."""
    y = np.maximum(L["rms"], -25) * 0.4 + np.maximum(L["high"], -25) * 0.4 + np.clip(L["flux"], -25, None) * 0.4
    for k in (16, 8, 4):
        if k > b - a:
            continue
        w = y[b - k:b]
        w = w[:-1] if k > 4 else w          # the last bar often cuts to silence before the drop
        slope = float(np.polyfit(np.arange(len(w)), w, 1)[0]) * k
        if slope >= 4.0 and np.mean(np.diff(w) > -0.5) >= 0.6:
            return k
    return 0


def name_sections(L: dict[str, np.ndarray], cuts: list[int]) -> list[Section]:
    segs = []
    for a, b in zip(cuts, cuts[1:]):
        if b > a:
            segs.append(Section(a, b, "groove", *(float(np.median(L[k][a:b])) for k in ("low", "high", "rms"))))
    full = [s.low > FULL_LOW and s.level > FULL_LEVEL for s in segs]
    if not any(full):
        return segs
    first, last = full.index(True), len(full) - 1 - full[::-1].index(True)
    for i, s in enumerate(segs):
        if not full[i]:
            s.name = "intro" if i < first else "end" if i > last else "breakdown"
        elif i and not full[i - 1]:
            before = segs[i - 1]
            # the low end was gone and it all comes back at once. After an intro that's only a drop
            # if something built up to it; otherwise it's the groove starting.
            back = before.low < FULL_LOW - 1 and (s.level - before.level >= 4 or s.low - before.low >= 10)
            if back and (i > first or _rise(L, before.start, before.end)):
                s.name = "drop"
    out: list[Section] = []
    for i, s in enumerate(segs):
        if s.name in ("intro", "breakdown") and i + 1 < len(segs) and segs[i + 1].name == "drop":
            k = _rise(L, s.start, s.end)
            if k and s.bars - k >= 4:
                out.append(Section(s.start, s.end - k, s.name, s.low, s.high, s.level))
                out.append(Section(s.end - k, s.end, "build", s.low, s.high, s.level))
                continue
            if k:
                s.name = "build"
        out.append(s)
    drops = [s for s in out if s.name == "drop"]
    if drops:
        punch = [float(np.mean(L["rms"][s.start:s.start + 8]) + 0.5 * np.mean(L["low"][s.start:s.start + 8])) for s in drops]
        top = max(punch)
        for s, p in zip(drops, punch):
            s.size = 5 if p >= top - 0.75 else 4 if p >= top - 2.5 else 3
    return out


def find_sections(T: BeatTable, grid: Grid) -> list[Section]:
    L = bar_levels(T, grid)
    return name_sections(L, cut_points(L)) if len(L["low"]) else []


# ---------------------------------------------------------------------------
# fingerprint
# ---------------------------------------------------------------------------

PRINT_PAIRS = 32          # neighbouring semitones compared, per half beat: 64 bits a beat
PRINT_LOW = 3             # the first pair starts here, which leaves room to try a pitch shift each way
KEEP_BITS = 0.6           # live: judge by the clearest 60% of the bits


def print_values(half: np.ndarray, before: np.ndarray | None = None, shift: int = 0) -> np.ndarray:
    """How the balance between neighbouring semitones changed since the last half beat. EQ, level,
    hats and noise move neighbours together, so they cancel out; the notes don't.
    half: n x 2 x SEMI_BANDS. Returns n x 64."""
    n = len(half)
    rows = half.reshape(2 * n, -1)
    a = PRINT_LOW + shift
    pairs = rows[:, a:a + PRINT_PAIRS] - rows[:, a + 1:a + PRINT_PAIRS + 1]
    first = pairs[:1] if before is None else (before[a:a + PRINT_PAIRS] - before[a + 1:a + PRINT_PAIRS + 1])[None]
    return np.diff(pairs, axis=0, prepend=first).reshape(n, 2 * PRINT_PAIRS)


def pack(bits: np.ndarray) -> np.ndarray:
    """n x 64 true/false -> n 64-bit numbers."""
    return np.packbits(bits, axis=1).view(np.uint64)[:, 0].copy()


# ---------------------------------------------------------------------------
# the whole song
# ---------------------------------------------------------------------------

@dataclass
class SongStudy:
    grid: Grid
    duration: float
    beats: int
    bars: int
    sections: list[Section]
    levels: np.ndarray        # per bar, 0..255: how full it is
    prints: np.ndarray        # per beat (from beat 0), uint64
    extra: dict = field(default_factory=dict)

    @property
    def drops(self) -> list[tuple[int, int]]:
        return [(s.start, s.size) for s in self.sections if s.name == "drop"]


def study_features(F: Features, center_bpm: float = 128.0) -> SongStudy:
    grid = find_grid(F, center_bpm)
    T = beat_table(F, grid)
    L = bar_levels(T, grid)
    full = 255 * np.clip(squash(L["rms"]) * 0.6 + squash(L["low"]) * 0.4, 0, 1) if len(L["low"]) else np.zeros(0)
    return SongStudy(grid, F.duration, len(T), len(L["low"]), find_sections(T, grid), full.astype(np.uint8),
                     pack(print_values(T.half) > 0) if len(T) else np.zeros(0, np.uint64))


def study_audio(y: np.ndarray, sr: int, center_bpm: float = 128.0) -> SongStudy:
    return study_features(batch_features(y, sr), center_bpm)
