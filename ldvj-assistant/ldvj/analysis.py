"""Audio analysis: onsets, tempo, beat phase, downbeat, and song structure.

Everything here is numpy-only and time-agnostic: you feed samples with the
time of their first sample, and it works the same for a live input (time =
monotonic clock) and for a file (time = seconds into the track).
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from .clock import BeatClock

HOP = 512
WIN = 2048
LOW_BAND = (30.0, 150.0)
HIGH_BAND = (4000.0, 16000.0)


@dataclass
class Frame:
    t: float          # time of the frame centre
    flux: float       # spectral flux, all bands
    low_flux: float   # spectral flux, kick band
    low_db: float
    high_db: float
    rms_db: float


class FeatureExtractor:
    def __init__(self, sr: int):
        self.sr = sr
        self.window = np.hanning(WIN).astype(np.float32)
        freqs = np.fft.rfftfreq(WIN, 1.0 / sr)
        self.low = (freqs >= LOW_BAND[0]) & (freqs < LOW_BAND[1])
        self.high = (freqs >= HIGH_BAND[0]) & (freqs < HIGH_BAND[1])
        self.buf = np.zeros(0, dtype=np.float32)
        self.buf_t = None            # time of buf[0]
        self.prev_log = None

    def feed(self, samples: np.ndarray, t0: float) -> list[Frame]:
        if samples.ndim > 1:
            samples = samples.mean(axis=1)
        samples = samples.astype(np.float32, copy=False)
        if self.buf_t is None or len(self.buf) == 0:
            self.buf_t = t0
        self.buf = np.concatenate([self.buf, samples])
        out = []
        while len(self.buf) >= WIN:
            seg = self.buf[:WIN] * self.window
            mag = np.abs(np.fft.rfft(seg))
            lg = np.log1p(100.0 * mag)
            if self.prev_log is None:
                self.prev_log = lg
            d = np.maximum(lg - self.prev_log, 0.0)
            self.prev_log = lg
            p = mag ** 2
            eps = 1e-12
            out.append(Frame(
                t=self.buf_t + (WIN / 2) / self.sr,
                flux=float(d.sum()),
                low_flux=float(d[self.low].sum()),
                low_db=10 * math.log10(p[self.low].mean() + eps),
                high_db=10 * math.log10(p[self.high].mean() + eps),
                rms_db=10 * math.log10(float(np.mean(self.buf[:WIN] ** 2)) + eps),
            ))
            self.buf = self.buf[HOP:]
            self.buf_t += HOP / self.sr
        return out


def onset_signal(flux: np.ndarray, low_flux: np.ndarray) -> np.ndarray:
    """Combine broadband and kick-band flux into one onset envelope."""
    def z(x):
        x = x - x.mean()
        s = x.std()
        return x / s if s > 1e-9 else x
    o = z(flux) + 1.5 * z(low_flux)
    return np.maximum(o, 0.0)


def _interp(x: np.ndarray, idx: np.ndarray) -> np.ndarray:
    return np.interp(idx, np.arange(len(x)), x, left=0.0, right=0.0)


def estimate_tempo(env: np.ndarray, fps: float, center_bpm: float = 128.0,
                   lo: float = 70.0, hi: float = 180.0) -> tuple[float, float]:
    """Tempo (bpm) and a 0..1 confidence from an onset envelope."""
    if len(env) < fps * 3:
        return 0.0, 0.0
    x = env - env.mean()
    n = len(x)
    spec = np.fft.rfft(x, 2 * n)
    ac = np.fft.irfft(spec * np.conj(spec))[:n]
    if ac[0] <= 0:
        return 0.0, 0.0
    ac = ac / ac[0]
    bpms = np.arange(lo, hi, 0.05)
    lags = 60.0 * fps / bpms
    score = np.zeros_like(bpms)
    for k, w in ((1, 1.0), (2, 0.7), (4, 0.7), (8, 0.5)):
        if (lags * k).max() < n - 1:
            score += w * _interp(ac, lags * k)
    prior = np.exp(-0.5 * (np.log2(bpms / center_bpm) / 0.45) ** 2)
    total = score * prior
    i = int(np.argmax(total))
    best = float(bpms[i])
    conf = float(max(0.0, min(1.0, score[i] / 3.0)))
    return best, conf


def _kick_power(low_pow: np.ndarray, idx: np.ndarray) -> float:
    """Mean of the strongest low-band power just after each position (where a kick peaks)."""
    n = len(low_pow)
    tot, cnt = 0.0, 0
    for i in idx:
        a = int(round(i))
        if 0 <= a < n:
            tot += float(low_pow[a:min(n, a + 4)].max())
            cnt += 1
    return tot / max(cnt, 1)


def resolve_offbeat(low_pow: np.ndarray, positions: np.ndarray, period: float) -> bool:
    """True if the half-beat-shifted grid hits harder in the low end (we locked to the offbeat)."""
    half = positions + period / 2
    half = half[(half >= 0) & (half < len(low_pow))]
    on = positions[(positions >= 0) & (positions < len(low_pow))]
    if len(on) < 2 or len(half) < 2:
        return False
    return _kick_power(low_pow, half) > 1.25 * _kick_power(low_pow, on)


def estimate_phase(env: np.ndarray, fps: float, bpm: float, t_last: float,
                   beats: int = 12, low_pow: np.ndarray | None = None) -> tuple[float, float]:
    """Time of a beat near t_last, and how peaky the comb was (confidence)."""
    period = 60.0 * fps / bpm
    n = len(env)
    k = np.arange(min(beats, int((n - 1) / period)))
    if len(k) < 3:
        return t_last, 0.0
    phases = np.arange(0.0, period, 0.25)
    idx = (n - 1) - phases[:, None] - k[None, :] * period
    scores = _interp(env, idx.ravel()).reshape(idx.shape).sum(axis=1)
    j = int(np.argmax(scores))
    conf = float((scores[j] - scores.mean()) / (scores.std() + 1e-9))
    ph = phases[j]
    if low_pow is not None:
        pos = (n - 1) - ph - k * period
        if resolve_offbeat(low_pow, pos[::-1], period):
            ph = (ph - period / 2) % period
    return t_last - ph / fps, conf


# ---------------------------------------------------------------------------
# Structure: groove / breakdown / build / drop
# ---------------------------------------------------------------------------

GROOVE, BREAKDOWN, BUILD, DROP = "groove", "breakdown", "build", "drop"


@dataclass
class BarStats:
    bar: int
    low_db: float
    high_db: float
    rms_db: float
    onsets: float     # rhythmic activity (dB of mean flux)


@dataclass
class StructureState:
    section: str = GROOVE
    section_since_bar: int = 0
    energy: float = 0.5               # 0..1, relative to what this set has played so far
    build_bars: int = 0
    build_strength: float = 0.0       # 0..1
    drop_expected_beat: int | None = None
    drop_confidence: float = 0.0
    last_drop_beat: int | None = None
    events: list = field(default_factory=list)


class StructureTracker:
    """Per-beat and per-bar section tracking plus fast drop detection."""

    def __init__(self, clock: BeatClock):
        self.clock = clock
        self.state = StructureState()
        self._beat_frames: list[Frame] = []
        self._cur_beat: int | None = None
        self._beats: deque = deque(maxlen=64)        # (beat, low, high, rms, onsets)
        self._bars: deque[BarStats] = deque(maxlen=128)
        self._recent_frames: deque[Frame] = deque(maxlen=200)
        self._down_acc = np.zeros(4)
        self._phrase_acc = np.zeros(32)
        self._rms_hist: deque = deque(maxlen=2048)
        self._prev_beat_feat = None
        self.auto_downbeat = True
        self.auto_phrase = True

    # -- references -------------------------------------------------------
    def _ref_low(self) -> float | None:
        if len(self._bars) < 2:
            return None
        return float(np.percentile([b.low_db for b in self._bars], 80))

    # -- per frame (fast path) -------------------------------------------
    def on_frame(self, f: Frame) -> list:
        events = []
        self._recent_frames.append(f)
        b = math.floor(self.clock.beat_at(f.t) + 1e-9)
        if self._cur_beat is None:
            self._cur_beat = b
        if b != self._cur_beat:
            events += self._close_beat(self._cur_beat)
            self._cur_beat = b
            self._beat_frames = []
        self._beat_frames.append(f)
        events += self._fast_drop_check(f)
        return events

    def _fast_drop_check(self, f: Frame) -> list:
        s = self.state
        if s.section not in (BREAKDOWN, BUILD):
            return []
        ref = self._ref_low()
        if ref is None or len(self._beats) < 4:
            return []
        recent_low = np.mean([x[1] for x in list(self._beats)[-4:]])
        if f.low_db > ref - 4.0 and f.low_db > recent_low + 9.0:
            beat = round(self.clock.beat_at(f.t))
            if s.last_drop_beat is not None and beat - s.last_drop_beat < 16:
                return []
            pos = self.clock.position(beat)
            s.section = DROP
            s.section_since_bar = pos.bar
            s.last_drop_beat = beat
            s.drop_expected_beat = None
            s.build_bars = 0
            return [("drop", beat, f.t), ("section", DROP, pos.bar)]
        return []

    # -- per beat --------------------------------------------------------
    def _close_beat(self, beat: int) -> list:
        fr = self._beat_frames
        if not fr:
            return []
        low = float(np.mean([x.low_db for x in fr]))
        high = float(np.mean([x.high_db for x in fr]))
        rms = float(np.mean([x.rms_db for x in fr]))
        # rhythmic activity in dB: rises smoothly through a snare roll, flat in a pad
        onsets = 10 * math.log10(float(np.mean([x.flux for x in fr])) + 1e-6)
        self._beats.append((beat, low, high, rms, onsets))
        self._rms_hist.append(rms)
        events = []

        # downbeat evidence: big changes tend to land on the ONE
        if self._prev_beat_feat is not None:
            pl, ph = self._prev_beat_feat
            nov = abs(low - pl) + 0.5 * abs(high - ph)
            self._down_acc *= 0.995
            self._down_acc[beat % 4] += nov
        self._prev_beat_feat = (low, high)
        if self.auto_downbeat and not self.clock.downbeat_locked and len(self._beats) >= 32:
            acc = self._down_acc
            j = int(np.argmax(acc))
            if acc[j] > 1.6 * np.median(acc) and j != self.clock.downbeat_offset:
                self.clock.downbeat_offset = j
                events.append(("downbeat_auto", j))

        pos = self.clock.position(beat)
        # early call: the kick is gone on the ONE of a bar -> breakdown now, not a bar later
        ref = self._ref_low()
        if (pos.beat_in_bar == 0 and ref is not None and self.state.section == GROOVE
                and low < ref - 10.0 and len(self._bars) >= 4
                and rms > -60 and rms > float(np.median(self._rms_hist)) - 25):
            self.state.section = BREAKDOWN
            self.state.section_since_bar = pos.bar
            events.append(("section", BREAKDOWN, pos.bar))
        if pos.beat_in_bar == self.clock.beats_per_bar - 1:
            events += self._close_bar(pos.bar)
        return events

    def _close_bar(self, bar: int) -> list:
        beats = [x for x in self._beats
                 if self.clock.position(x[0]).bar == bar]
        if len(beats) < 2:
            return []
        bs = BarStats(bar,
                      float(np.mean([x[1] for x in beats])),
                      float(np.mean([x[2] for x in beats])),
                      float(np.mean([x[3] for x in beats])),
                      float(np.mean([x[4] for x in beats])))
        self._bars.append(bs)
        s = self.state
        events = []
        if s.section == DROP and bar < s.section_since_bar:
            return events          # the last bar of the build, closed after the drop was heard
        if bs.rms_db < -60 or (len(self._rms_hist) > 32 and bs.rms_db < np.median(self._rms_hist) - 25):
            return events          # silence or a fade-out tail (end of a file, a gap): not a breakdown

        # energy 0..1 against the set so far
        if len(self._rms_hist) > 16:
            lo, hi = np.percentile(self._rms_hist, [10, 95])
            s.energy = float(np.clip((bs.rms_db - lo) / max(hi - lo, 1e-6), 0, 1))

        ref = self._ref_low()
        if ref is None:
            return []
        low_out = bs.low_db < ref - 8.0
        # trend only over the current low-end-out run, so the groove before it doesn't count
        run = []
        for b in reversed(self._bars):
            if b.low_db < ref - 8.0:
                run.append(b)
            else:
                break
        run = run[::-1][-4:]
        rising = False
        falling = False
        if len(run) >= 2:
            x = np.arange(len(run))
            slope_h = np.polyfit(x, [b.high_db for b in run], 1)[0]
            slope_o = np.polyfit(x, [b.onsets for b in run], 1)[0]
            slope_r = np.polyfit(x, [b.rms_db for b in run], 1)[0]
            k = 1.0 if len(run) >= 3 else 3.0     # two bars is thin evidence: ask for a steeper rise
            rising = (slope_h > 0.6 * k) or (slope_o > 0.5 * k) or (slope_r > 0.8 * k)
            falling = slope_r < -0.8 and slope_o < -0.5
            s.build_strength = float(np.clip(max(slope_h / 3.0, slope_o / 2.0, slope_r / 3.0), 0, 1))
        else:
            s.build_strength = 0.0

        old = s.section
        if low_out:
            if rising or (old == BUILD and not falling and s.build_bars < 32):
                new = BUILD
            else:
                new = BREAKDOWN
        else:
            new = GROOVE

        if new != old and not (old == DROP and new == GROOVE):
            s.section = new
            s.section_since_bar = bar
            events.append(("section", new, bar))
            # phrase evidence: sections change at phrase tops
            self._phrase_acc *= 0.9
            self._phrase_acc[bar % self.clock.phrase_bars] += 1.0
            if self.auto_phrase and not self.clock.phrase_locked:
                acc = self._phrase_acc[: self.clock.phrase_bars]
                j = int(np.argmax(acc))
                if acc[j] >= 1.5 and acc[j] > 1.5 * (np.sort(acc)[-2] + 1e-6) and j != self.clock.phrase_offset:
                    self.clock.phrase_offset = j
                    events.append(("phrase_auto", j))
        elif old == DROP and bar + 1 - s.section_since_bar >= self.clock.phrase_bars:
            s.section = GROOVE
            s.section_since_bar = bar + 1
            events.append(("section", GROOVE, bar + 1))

        if s.section == BUILD:
            s.build_bars += 1
            next_beat = (bar + 1) * self.clock.beats_per_bar + self.clock.downbeat_offset
            target = self.clock.next_boundary_beat(next_beat - 1, self.clock.phrase_bars)
            s.drop_expected_beat = target
            s.drop_confidence = float(np.clip(0.3 + 0.1 * s.build_bars + 0.3 * s.build_strength, 0, 0.95))
            events.append(("drop_expected", target, s.drop_confidence))
        elif s.section == BREAKDOWN:
            s.build_bars = 0
            s.drop_confidence = 0.0
        elif s.section == GROOVE:
            s.build_bars = 0
            s.drop_expected_beat = None
            s.drop_confidence = 0.0
        return events


# ---------------------------------------------------------------------------
# Live analyzer: features + tempo/phase following + structure
# ---------------------------------------------------------------------------

class LiveAnalyzer:
    def __init__(self, sr: int, clock: BeatClock, center_bpm: float = 128.0):
        self.sr = sr
        self.fps = sr / HOP
        self.clock = clock
        self.center_bpm = center_bpm
        self.fx = FeatureExtractor(sr)
        self.structure = StructureTracker(clock)
        self.frames: deque[Frame] = deque(maxlen=int(self.fps * 10))
        self.follow_audio = True        # False when Link or a person drives the clock
        self.tempo_conf = 0.0
        self.phase_conf = 0.0
        self.level_db = -90.0
        self._since_update = 0
        self._bpm_candidate = None
        self._bpm_votes = 0

    def feed(self, samples: np.ndarray, t0: float) -> list:
        events = []
        for f in self.fx.feed(samples, t0):
            self.frames.append(f)
            self.level_db = f.rms_db
            self._since_update += 1
            if self._since_update >= int(self.fps / 4):
                self._since_update = 0
                self._update_grid(f.t)
            events += self.structure.on_frame(f)
        return events

    def _update_grid(self, t_now: float) -> None:
        if not self.follow_audio or len(self.frames) < self.fps * 4:
            return
        fr = list(self.frames)
        if np.mean([x.rms_db for x in fr[-int(self.fps):]]) < -60:
            return   # silence: hold the grid
        env = onset_signal(np.array([x.flux for x in fr]), np.array([x.low_flux for x in fr]))
        if not self.clock.tempo_locked:
            bpm, conf = estimate_tempo(env, self.fps, self.center_bpm)
            self.tempo_conf = conf
            if bpm > 0 and conf > 0.15:
                if abs(bpm - self.clock.bpm) / self.clock.bpm > 0.015:
                    # require the new tempo twice in a row before jumping
                    if self._bpm_candidate and abs(bpm - self._bpm_candidate) / bpm < 0.01:
                        self._bpm_votes += 1
                    else:
                        self._bpm_candidate, self._bpm_votes = bpm, 1
                    if self._bpm_votes >= 2:
                        self.clock.set_bpm(bpm, t_now)
                        self._bpm_votes = 0
                else:
                    self.clock.set_bpm(0.8 * self.clock.bpm + 0.2 * bpm, t_now)
        low_pow = 10 ** (np.array([x.low_db for x in fr]) / 10)
        bt, pconf = estimate_phase(env, self.fps, self.clock.bpm, fr[-1].t, low_pow=low_pow)
        self.phase_conf = pconf
        if pconf > 1.5:
            self.clock.align_beat(bt, gain=0.25)


# ---------------------------------------------------------------------------
# Offline (TimeCoder)
# ---------------------------------------------------------------------------

@dataclass
class TrackAnalysis:
    bpm: float
    first_beat: float
    duration: float
    clock: BeatClock
    bars: list[BarStats]
    sections: list[tuple[int, str]]          # (bar, section) changes
    drops: list[int]                         # beat indices
    events: list


def analyze_track(samples: np.ndarray, sr: int, center_bpm: float = 128.0,
                  bpm: float | None = None, first_downbeat: float | None = None,
                  phrase_bars: int = 8) -> TrackAnalysis:
    """Two-pass analysis of a whole track: a fixed beat grid, then structure."""
    if samples.ndim > 1:
        samples = samples.mean(axis=1)
    fx = FeatureExtractor(sr)
    frames = fx.feed(samples, 0.0)
    fps = sr / HOP
    env = onset_signal(np.array([f.flux for f in frames]), np.array([f.low_flux for f in frames]))
    if bpm is None:
        # use the busiest 60s for tempo
        bpm, _ = estimate_tempo(env[: int(fps * 60)] if len(env) > fps * 60 else env, fps, center_bpm)
        if bpm <= 0:
            bpm = center_bpm
        # refine against the whole track with a tight comb
        bpm = _refine_bpm(env, fps, bpm)
    # global phase: best comb alignment over the whole track
    period = 60.0 * fps / bpm
    phases = np.arange(0.0, period, 0.25)
    k = np.arange(int((len(env) - 1) / period))
    idx = phases[:, None] + k[None, :] * period
    scores = _interp(env, idx.ravel()).reshape(idx.shape).sum(axis=1)
    ph = phases[int(np.argmax(scores))]
    low_pow = 10 ** (np.array([f.low_db for f in frames]) / 10)
    if resolve_offbeat(low_pow, ph + k * period, period):
        ph = (ph + period / 2) % period
    t0 = frames[0].t if frames else 0.0
    first_beat = t0 + ph / fps
    clock = BeatClock(bpm=bpm, anchor=first_beat, phrase_bars=phrase_bars)
    clock.tempo_locked = True
    if first_downbeat is not None:
        clock.mark_phrase(first_downbeat)
    st = StructureTracker(clock)
    events = []
    for f in frames:
        events += st.on_frame(f)
    # second pass with the downbeat/phrase it settled on, so early bars are labelled right
    if first_downbeat is None:
        clock.downbeat_locked = clock.phrase_locked = True
        st = StructureTracker(clock)
        events = []
        for f in frames:
            events += st.on_frame(f)
    sections = [(e[2], e[1]) for e in events if e[0] == "section"]
    drops = [e[1] for e in events if e[0] == "drop"]
    return TrackAnalysis(bpm=bpm, first_beat=first_beat, duration=len(samples) / sr,
                         clock=clock, bars=list(st._bars), sections=sections,
                         drops=drops, events=events)


def _refine_bpm(env: np.ndarray, fps: float, bpm: float) -> float:
    best, best_s = bpm, -1.0
    for cand in np.arange(bpm - 1.0, bpm + 1.0, 0.01):
        period = 60.0 * fps / cand
        k = np.arange(int((len(env) - 1) / period))
        phases = np.arange(0.0, period, 0.5)
        idx = phases[:, None] + k[None, :] * period
        s = _interp(env, idx.ravel()).reshape(idx.shape).sum(axis=1).max()
        if s > best_s:
            best, best_s = float(cand), s
    return round(best, 2)
