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
from .songid import SongTracker

HOP = 512
ONSET_LAG = -0.009     # s: the onset curve marks a kick this much before it lands (window centre); measured
WIN = 2048
LOW_BAND = (30.0, 150.0)
HIGH_BAND = (4000.0, 16000.0)
SEMI_LOW = 415.3       # G#4: semitone levels start here (kick and bass stay out of a song's fingerprint)
SEMI_BANDS = 40        # ... and run up to B7


@dataclass
class Frame:
    t: float          # time of the frame centre
    flux: float       # spectral flux, all bands
    low_flux: float   # spectral flux, kick band
    low_db: float
    high_db: float
    rms_db: float
    low_share: float = 0.0      # share of the frame's power in the kick band (kicks are mostly low end)
    chroma: np.ndarray | None = None  # 12 pitch classes, for chord changes (where bars start)
    bands: np.ndarray | None = None   # 8 coarse log bands: the overall sound (for telling songs apart)
    semis: np.ndarray | None = None   # level of each semitone (log10): recognising songs you've studied


class FeatureExtractor:
    def __init__(self, sr: int):
        self.sr = sr
        self.window = np.hanning(WIN).astype(np.float32)
        freqs = np.fft.rfftfreq(WIN, 1.0 / sr)
        self.low = (freqs >= LOW_BAND[0]) & (freqs < LOW_BAND[1])
        self.high = (freqs >= HIGH_BAND[0]) & (freqs < HIGH_BAND[1])
        tonal = (freqs >= 100.0) & (freqs <= 2000.0)
        self.tonal = np.flatnonzero(tonal)
        self.pc = (np.round(12 * np.log2(freqs[tonal] / 440.0)).astype(int)) % 12
        self.band_idx = np.searchsorted(freqs, np.geomspace(40.0, 12000.0, 9))
        self._semi_weights(freqs)
        self.buf = np.zeros(0, dtype=np.float32)
        self.buf_t = None            # time of buf[0]
        self.prev_log = None

    def _semi_weights(self, freqs: np.ndarray) -> None:
        """How much of each FFT bin falls in each semitone: shares of a bin, not whole bins, so a
        44.1 kHz file and a 48 kHz interface measure the same thing."""
        half = (freqs[1] - freqs[0]) / 2
        edges = SEMI_LOW * 2 ** ((np.arange(SEMI_BANDS + 1) - 0.5) / 12)
        self.semi_bins = slice(int(np.searchsorted(freqs, edges[0] - half)),
                               int(np.searchsorted(freqs, edges[-1] + half)) + 1)
        f = freqs[self.semi_bins][:, None]
        share = np.minimum(f + half, edges[1:]) - np.maximum(f - half, edges[:-1])
        self.semi_w = (np.maximum(share, 0) / np.diff(edges)).astype(np.float32)

    def semitones(self, power: np.ndarray) -> np.ndarray:
        """Level of each semitone band, for one frame's power spectrum or a stack of them."""
        return np.log10(power[..., self.semi_bins] @ self.semi_w + 1e-9)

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
            lo_p = float(p[self.low].sum())
            chroma = np.bincount(self.pc, weights=mag[self.tonal], minlength=12)
            bands = np.log10(np.add.reduceat(p, self.band_idx)[:8] + 1e-10)
            out.append(Frame(
                t=self.buf_t + (WIN / 2) / self.sr,
                flux=float(d.sum()),
                low_flux=float(d[self.low].sum()),
                low_db=10 * math.log10(p[self.low].mean() + eps),
                high_db=10 * math.log10(p[self.high].mean() + eps),
                rms_db=10 * math.log10(float(np.mean(self.buf[:WIN] ** 2)) + eps),
                low_share=lo_p / (float(p[1:].sum()) + eps),
                chroma=chroma,
                bands=bands,
                semis=self.semitones(p),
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
    # the kick band counts in proportion to how much is really there: with no kick (an intro,
    # a breakdown) its noise must not drown the hats, claps and chords that carry the beat
    low = low_flux - low_flux.mean()
    o = z(flux) + 1.5 * low / (low_flux.std() + 1.0)
    return np.maximum(o, 0.0)


def _interp(x: np.ndarray, idx: np.ndarray) -> np.ndarray:
    return np.interp(idx, np.arange(len(x)), x, left=0.0, right=0.0)


def kick_fit(low_pow: np.ndarray, fps: float, bpm: float, hit_rate: bool = False) -> float:
    """How well a beat grid at this tempo sits on the kicks: the mean low-end peak at the beats,
    for the best phase. A grid at the true tempo lands on every kick; a 3:2 or 4:3 relative
    keeps landing between them."""
    period = 60.0 * fps / bpm
    n = len(low_pow)
    k = np.arange(int((n - 4) / period))
    if len(k) < 4:
        return 0.0
    # peak low power in a small window at each candidate position
    peak = np.maximum.reduce([np.roll(low_pow, -i) for i in range(3)])
    best, best_idx = 0.0, None
    for ph in np.arange(0.0, period, 1.0):
        idx = (ph + k * period).astype(int)
        m = float(peak[idx].mean())
        if m > best:
            best, best_idx = m, idx
    if hit_rate:
        # share of the grid's beats that land on a kick
        return float(np.mean(peak[best_idx] > 0.4 * float(np.percentile(peak, 99))))
    return best


RELATED = (1.5, 2 / 3, 4 / 3, 0.75)    # tempos a rolling bassline or hats can masquerade as


def disambiguate_tempo(bpm: float, low_pow: np.ndarray | None, fps: float,
                       lo: float = 70.0, hi: float = 185.0) -> float:
    """Pick between a tempo and its 3:2 / 4:3 relatives by which one sits on the kicks."""
    if low_pow is None or len(low_pow) < fps * 4 or bpm <= 0:
        return bpm
    if float(low_pow.max()) < 4 * float(np.median(low_pow)):
        return bpm                       # no kick to judge by
    here = kick_fit(low_pow, fps, bpm)
    best, best_fit = bpm, here
    for r in RELATED:
        c = bpm * r
        if lo <= c <= hi:
            f = kick_fit(low_pow, fps, c)
            # only for four-on-the-floor: the new grid must find a kick on nearly every beat
            # (in 3/4 or broken beats a related tempo can hit more kicks without being right)
            if f > 1.2 * best_fit and kick_fit(low_pow, fps, c, hit_rate=True) >= 0.8:
                best, best_fit = c, f
    return best


def tempo_curve(env: np.ndarray, fps: float, lo: float = 70.0, hi: float = 185.0) -> tuple[np.ndarray, np.ndarray]:
    """How well every tempo from lo to hi repeats in an onset envelope: (bpms, score)."""
    bpms = np.arange(lo, hi, 0.05)
    score = np.zeros_like(bpms)
    x = env - env.mean()
    n = len(x)
    spec = np.fft.rfft(x, 2 * n)
    ac = np.fft.irfft(spec * np.conj(spec))[:n]
    if ac[0] <= 0:
        return bpms, score
    ac = ac / ac[0]
    lags = 60.0 * fps / bpms
    for k, w in ((1, 1.0), (2, 0.7), (4, 0.7), (8, 0.5)):
        if (lags * k).max() < n - 1:
            score += w * _interp(ac, lags * k)
    return bpms, score


def tempo_prior(bpms: np.ndarray, center_bpm: float) -> np.ndarray:
    return np.exp(-0.5 * (np.log2(bpms / center_bpm) / 0.45) ** 2)


def estimate_tempo(env: np.ndarray, fps: float, center_bpm: float = 128.0,
                   lo: float = 70.0, hi: float = 185.0) -> tuple[float, float]:
    """Tempo (bpm) and a 0..1 confidence from an onset envelope."""
    if len(env) < fps * 3:
        return 0.0, 0.0
    bpms, score = tempo_curve(env, fps, lo, hi)
    if not score.any():
        return 0.0, 0.0
    i = int(np.argmax(score * tempo_prior(bpms, center_bpm)))
    return float(bpms[i]), float(max(0.0, min(1.0, score[i] / 3.0)))


def _kick_at(low_pow: np.ndarray, idx: np.ndarray, env: np.ndarray | None = None) -> float:
    """How much it sounds like a kick lands at these positions: the low end jumps up right there,
    on a clear hit. (How LOUD the low end is just after says less: a long, boomy kick is loudest
    a good 16th after it lands.)"""
    a = np.round(np.asarray(idx)).astype(int)
    a = a[(a >= 0) & (a < len(low_pow))]
    if len(a) < 2:
        return 0.0
    lp = np.pad(low_pow, (3, 6), mode="edge")
    after = np.max([lp[a + 3 + k] for k in range(6)], axis=0)
    before = np.mean([lp[a + k] for k in range(3)], axis=0)
    jump = float(np.maximum(after - before, 0.0).mean())
    if env is None:
        return jump
    e = np.pad(env, 1, mode="edge")
    return jump * float(np.max([e[a + k] for k in range(3)], axis=0).mean())


def best_kick_shift(low_pow: np.ndarray, positions: np.ndarray, period: float,
                    env: np.ndarray | None = None) -> float:
    """How far (in frames, later) the grid should move so beats sit on the kick: checks every
    16th of the beat, because hats, rimshots and rolling bass can pull the comb a 16th or 8th off."""
    if float(np.max(low_pow, initial=0.0)) < 4 * float(np.median(low_pow)):
        return 0.0        # no kick to go by (intro, breakdown): trust the comb
    here = _kick_at(low_pow, positions, env)
    cands = {q * period / 4: _kick_at(low_pow, np.asarray(positions) + q * period / 4, env) for q in (1, 2, 3)}
    shift, best = max(cands.items(), key=lambda kv: kv[1])
    return shift if best > 1.25 * here and best > 0 else 0.0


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
        ph = (ph - best_kick_shift(low_pow, pos[::-1], period, env)) % period
    return t_last - ph / fps, conf


# ---------------------------------------------------------------------------
# Structure: groove / breakdown / build / drop
# ---------------------------------------------------------------------------

INTRO, GROOVE, BREAKDOWN, BUILD, DROP = "intro", "groove", "breakdown", "build", "drop"
WAITING, END = "waiting", "end"     # no song playing / a song's outro
SILENCE_DB = -50.0                  # below this (and well under the song) counts as nothing playing
ACC = 12          # downbeat evidence is kept over 12 beats so it folds into bars of 3 or 4


@dataclass
class BarStats:
    bar: int
    low_db: float
    high_db: float
    rms_db: float
    onsets: float     # rhythmic activity (dB of mean flux)
    kick: bool = True


@dataclass
class StructureState:
    section: str = WAITING            # no song yet; sound after silence starts one (in its intro)
    section_since_bar: int = 0
    energy: float = 0.5               # 0..1, relative to what this set has played so far
    build_bars: int = 0
    build_strength: float = 0.0       # 0..1
    drop_expected_beat: int | None = None
    drop_confidence: float = 0.0
    last_drop_beat: int | None = None
    kick_seen: bool = False
    grid_conf: float = 1.0            # how sure the beat grid is (live: from the phase lock)
    song_active: bool = False
    song_start_t: float | None = None
    song_number: int = 0              # songs heard so far (silence-separated or blended)
    key: str = ""                     # the current song's key, e.g. "A min"
    change_score: float = 0.0         # how far the music has drifted from this song (4+ = new song)
    winding_down: bool = False        # late in the song and thinning out / fading: the outro, kick or not
    track: dict | None = None         # a song from your library recognised: its layout and where we are in it
    events: list = field(default_factory=list)


class StructureTracker:
    """Per-beat and per-bar section tracking, downbeat and meter finding, fast drop detection."""

    def __init__(self, clock: BeatClock, meter: str | int = "auto"):
        self.clock = clock
        self.state = StructureState()
        self._beat_frames: list[Frame] = []
        self._cur_beat: int | None = None
        self._beats: deque = deque(maxlen=64)        # (beat, low, high, rms, onsets, kick)
        self._bars: deque[BarStats] = deque(maxlen=128)
        self._recent_frames: deque[Frame] = deque(maxlen=400)
        self.songs = SongTracker(clock.phrase_bars)
        self.bar_log: list = []                      # (bar, low, high, rms, harmony, kick) for every bar heard
        self._song_i = 0                             # where the current song starts in bar_log
        self.library = None                          # a Library: recognises songs you've studied
        self._bar_chroma: list = []
        self._down_acc = np.zeros(ACC)
        self._phrase_acc = np.zeros(32)
        self._rms_hist: deque = deque(maxlen=2048)
        self._chroma_hist: deque = deque(maxlen=2)
        self._prev_low = None
        self._ema = {"harm": 1e-3, "dlow": 1e-3, "peak": 1e-3}
        self._n_beats = 0
        self._meter_candidate = None
        self._meter_votes = 0
        self.meter_mode = meter                      # "auto", 3 or 4
        self._loud_run: list[float] = []
        self._quiet_since: float | None = None
        self._song_rms: list[float] = []
        self._song_bars: list[BarStats] = []
        self._wind_carry = False
        self._disagree = 0
        self._disagree_start = None
        self._early_bar = None
        self._drop_watch = None                       # (drop beat, section before it) until confirmed
        self.anchored = False                         # phrase/ONE set from the song start or a drop
        self._db_candidate = None
        self._fill_guard = None                       # bar of an early breakdown call (could be a fill)
        self._kick_peaks: deque = deque(maxlen=24)   # how hard this song's kick hits (low-band attack)
        self._db_votes = 0
        self.fresh_grid_per_song = True               # live: a new song (after silence) clears corrections
        self.hold_until_beat: int | None = None       # a section a person set holds until here
        self.auto_downbeat = True
        self.auto_phrase = True
        if meter in (3, 4):
            clock.set_meter(int(meter))

    # -- references -------------------------------------------------------
    def _ref_low(self) -> float | None:
        kb = [b.low_db for b in self._bars if b.kick]
        if len(kb) < 2:
            return None
        return float(np.percentile(kb, 80))

    # -- per frame (fast path) -------------------------------------------
    def _reset_song(self) -> None:
        """A new song: forget the last one's bars, kick level, downbeat and phrase evidence."""
        self._bars.clear()
        self._beats.clear()
        self._song_i = len(self.bar_log)
        self.state.track = None
        if self.library is not None:
            self.library.forget()
        self._down_acc[:] = 0
        self._phrase_acc[:] = 0
        self._chroma_hist.clear()
        self._prev_low = None
        self._ema = {"harm": 1e-3, "dlow": 1e-3, "peak": 1e-3}
        self._n_beats = 0
        self._song_rms = []
        self._song_bars = []
        self._wind_carry = False
        self.state.winding_down = False
        self._kick_peaks.clear()
        self._disagree = 0
        self._early_bar = None
        self._drop_watch = None
        self.anchored = False
        st = self.state
        st.kick_seen = False
        st.build_bars = 0
        st.drop_expected_beat = None
        st.drop_confidence = 0.0
        st.last_drop_beat = None

    def _winding_down(self, song_t: float, was: bool, section: str) -> bool:
        """Late in a song and thinning out: quieter AND fewer highs than the song usually has over
        the last 8 bars, or a steady fade. A full-energy section (build, drop) or the energy
        coming back clears it."""
        sb = self._song_bars
        if self._wind_carry:
            still = self._winding_now(sb, True, section)
            if not still:                    # the new song has taken over: its own stats from here
                self._wind_carry = False
                self._song_bars = sb[-8:]
            return still
        if len(sb) < 32 or song_t < 90:
            return False
        return self._winding_now(sb, was, section)

    @staticmethod
    def _winding_now(sb: list, was: bool, section: str) -> bool:
        if section in (BUILD, DROP):
            return False
        last = sb[-8:]
        med_r = float(np.median([b.rms_db for b in sb]))
        med_h = float(np.median([b.high_db for b in sb]))
        r8 = float(np.mean([b.rms_db for b in last]))
        h8 = float(np.mean([b.high_db for b in last]))
        if r8 >= med_r - (1.0 if was else 0.5):
            return False
        thinner = r8 < med_r - 2.5 and h8 < med_h - 3.0
        rs = [b.rms_db for b in last]
        steps = np.diff(rs)
        slope = float(np.polyfit(np.arange(len(rs)), rs, 1)[0])
        # a steady fade, not a step down (the kick dropping out for a breakdown is a step)
        fade = slope < -0.4 and r8 < med_r - 1.5 and np.mean(steps < 0) >= 0.6 and steps.min() > -3.0
        kicks = sum(b.kick for b in last)
        # a breakdown in the middle of a song is quieter too: without a kick, only a fade counts
        return was or fade or (thinner and kicks == len(last))

    def _song_detect(self, f: Frame) -> list:
        s = self.state
        song_med = float(np.median(self._song_rms)) if len(self._song_rms) > 8 else None
        quiet_level = SILENCE_DB if song_med is None else max(SILENCE_DB, song_med - 30.0)
        if not s.song_active:
            if f.rms_db > SILENCE_DB:
                self._loud_run.append(f.t)
            else:
                self._loud_run = []
            if self._loud_run and self._loud_run[-1] - self._loud_run[0] >= 0.25:
                self._reset_song()
                # your ONE/phrase corrections belonged to the last song: this one gets counted fresh
                # (corrections hold through DJ blends, which stay on the phrase; nudges always stay)
                if self.fresh_grid_per_song:
                    self.clock.downbeat_locked = self.clock.phrase_locked = False
                s.song_active = True
                s.song_start_t = self._loud_run[0]
                self._loud_run = []
                bar = self.clock.position_at(s.song_start_t).bar
                s.section, s.section_since_bar = INTRO, bar
                self.songs.new_song(bar)
                s.song_number, s.key, s.change_score = self.songs.count, "", 0.0
                return [("song_start", s.song_start_t), ("section", INTRO, bar)]
            return []
        if f.rms_db < quiet_level:
            self._quiet_since = self._quiet_since or f.t
            if f.t - self._quiet_since >= 2.5:
                s.song_active = False
                self._quiet_since = None
                bar = self.clock.position_at(f.t).bar
                s.section, s.section_since_bar = WAITING, bar
                s.drop_expected_beat = None
                return [("song_end", f.t), ("section", WAITING, bar)]
        else:
            self._quiet_since = None
        return []

    def anchor_to_song_start(self) -> list:
        """Once the tempo is known: the song started on a ONE at the top of a phrase, so count
        bars from there. A person's own ONE/phrase setting always wins."""
        s, c = self.state, self.clock
        if not s.song_active or s.song_start_t is None or self.anchored:
            return []
        b0 = round(c.beat_at(s.song_start_t))
        if not c.downbeat_locked:
            c.downbeat_offset = b0 % c.beats_per_bar
        if not c.phrase_locked:
            bar0 = (b0 - c.downbeat_offset) // c.beats_per_bar
            c.phrase_offset = bar0 % c.phrase_bars
        self.anchored = True
        return [("anchored", s.song_start_t)]

    def _lock_in(self, beat: int) -> list:
        """A drop (or the kick arriving after an intro) lands on a ONE at the top of a phrase."""
        c = self.clock
        if not c.downbeat_locked:
            c.downbeat_offset = beat % c.beats_per_bar
        if not c.phrase_locked:
            bar = (beat - c.downbeat_offset) // c.beats_per_bar
            c.phrase_offset = bar % c.phrase_bars
        self.anchored = True
        return [("phrase_lock", beat)]

    def force_build(self, beat: int, drop_beat: int) -> None:
        """A person says the build starts now and drops at drop_beat."""
        s = self.state
        s.section, s.section_since_bar = BUILD, self.clock.position(beat).bar
        s.build_bars = max(s.build_bars, 1)
        s.drop_expected_beat, s.drop_confidence = drop_beat, 1.0
        self.hold_until_beat = drop_beat
        self._disagree = 0

    def force_drop(self, beat: int) -> None:
        """A person says it dropped on this beat (already marked as the top of a phrase)."""
        s = self.state
        s.section, s.section_since_bar = DROP, self.clock.position(beat).bar
        s.last_drop_beat, s.drop_expected_beat, s.build_bars = beat, None, 0
        s.kick_seen = True
        self._drop_watch = None
        self._disagree = 0
        self.hold_until_beat = None
        self.anchored = True

    def on_frame(self, f: Frame) -> list:
        events = self._song_detect(f)
        self._recent_frames.append(f)
        if not self.state.song_active:
            self._cur_beat = None
            self._beat_frames = []
            return events
        b = math.floor(self.clock.beat_at(f.t) + 1e-9)
        if self._cur_beat is None:
            self._cur_beat = b
        if b > self._cur_beat:            # (a grid nudge backwards must not close a beat twice)
            events += self._close_beat(self._cur_beat)
            self._cur_beat = b
            self._beat_frames = []
        self._beat_frames.append(f)
        events += self._fast_kick_check(f)
        return events

    def _fast_kick_check(self, f: Frame) -> list:
        """The kick arriving hard: a drop after a build/breakdown, or the groove starting after an intro."""
        s = self.state
        if s.section not in (INTRO, BREAKDOWN, BUILD, END) or len(self._beats) < 4:
            return []
        if f.low_share < 0.3:
            return []
        recent = list(self._beats)[-4:]
        recent_low = float(np.mean([x[1] for x in recent]))
        ref = self._ref_low()
        lf = [x.low_flux for x in list(self._recent_frames)[-90:-4]]
        base = float(np.median(lf)) if lf else 0.0
        if not (f.low_db > recent_low + 9.0 and f.low_flux > 4 * base + 1.0
                and (ref is None or f.low_db > ref - 4.0)):
            return []
        beat = round(self.clock.beat_at(f.t))
        if s.last_drop_beat is not None and beat - s.last_drop_beat < 16:
            return []
        # the kick coming in is the clearest beat there is: put the grid right on it
        if not self.clock.tempo_locked:
            self.clock.align_beat(f.t + self.clock.phase_trim, gain=1.0)
            beat = round(self.clock.beat_at(f.t))
        # kicks from (nearly) the first bar: the song simply started with them; the song start
        # is the better anchor. Later, a kick arriving is a ONE at the top of a phrase.
        early = s.song_start_t is not None and f.t - s.song_start_t < 2 * self.clock.beats_per_bar * self.clock.period
        before = (self.clock.downbeat_offset, self.clock.phrase_offset, self.anchored)
        pos0 = self.clock.position(beat)
        if (s.section == BREAKDOWN and self._fill_guard is not None
                and pos0.bar - self._fill_guard <= 1):
            # the "breakdown" was a fill: the groove never stopped
            s.section, s.section_since_bar = GROOVE, self._fill_guard
            self._fill_guard = None
            self._disagree = 0
            return [("section", GROOVE, s.section_since_bar)]
        lock = [] if early else self._lock_in(beat)
        pos = self.clock.position(beat)
        s.kick_seen = True
        s.drop_expected_beat = None
        self._disagree = 0
        prev = s.section
        song_bars = (f.t - s.song_start_t) / (self.clock.beats_per_bar * self.clock.period) if s.song_start_t else 99
        if s.section in (INTRO, END) and s.build_bars == 0 or (not s.kick_seen and song_bars < 8):
            # the kick arriving in a song's first bars is the groove starting, not a drop
            s.section = GROOVE
            s.section_since_bar = self.clock.position_at(s.song_start_t).bar if early else pos.bar
            return lock + [("section", GROOVE, s.section_since_bar)]
        s.section = DROP
        s.section_since_bar = pos.bar
        s.last_drop_beat = beat
        s.build_bars = 0
        self._drop_watch = (beat, prev, before)
        self.hold_until_beat = None
        return lock + [("drop", beat, f.t), ("section", DROP, pos.bar)]

    # -- per beat --------------------------------------------------------
    def _beat_kick(self, beat: int) -> bool:
        bt = self.clock.time_of_beat(beat)
        win = [x for x in self._recent_frames if bt - 0.05 <= x.t <= bt + 0.08]
        if not win:
            return False
        k = max(win, key=lambda x: x.low_flux)
        base = float(np.median([x.low_flux for x in self._beat_frames])) if self._beat_frames else 0.0
        ref = self._ref_low()
        loud_enough = ref is None or max(x.low_db for x in win) > ref - 10.0   # a pad's low edge isn't a kick
        if not (k.low_flux > 3 * base + 0.5 and k.low_share > 0.3 and loud_enough):
            return False
        kick_ref = float(np.median(self._kick_peaks)) if len(self._kick_peaks) >= 6 else 0.0
        if kick_ref > 0:
            # we know how hard this song's kick hits: a hit that strong on the beat is a kick,
            # even over a rolling bassline that never lets the low end go quiet
            hit = k.low_flux > 0.45 * kick_ref
        else:
            # first kicks of a song: also ask for a real jump in the low end (not a bass note
            # still ringing from the last beat)
            pre = [x.low_db for x in self._recent_frames if bt - 0.12 <= x.t < bt - 0.05]
            hit = not pre or max(x.low_db for x in win) > float(np.mean(pre)) + 6.0
        if hit:
            self._kick_peaks.append(k.low_flux)      # (median of the recent ones: one freak hit can't skew it)
        return hit

    def _close_beat(self, beat: int) -> list:
        fr = self._beat_frames
        if not fr:
            return []
        low = float(np.mean([x.low_db for x in fr]))
        high = float(np.mean([x.high_db for x in fr]))
        rms = float(np.mean([x.rms_db for x in fr]))
        # rhythmic activity in dB: rises smoothly through a snare roll, flat in a pad
        onsets = 10 * math.log10(float(np.mean([x.flux for x in fr])) + 1e-6)
        kick = self._beat_kick(beat)
        self._beats.append((beat, low, high, rms, onsets, kick))
        self._rms_hist.append(rms)
        self._n_beats += 1
        events = []

        # ---- downbeat + meter evidence: chord/texture changes, low-end changes, the hit on the beat
        chromas = [x.chroma for x in fr if x.chroma is not None]
        spec = None
        if chromas:
            c = np.mean(chromas, axis=0)
            spec = c / (np.linalg.norm(c) + 1e-9)
        harm = 0.0
        if spec is not None and len(self._chroma_hist) == 2 and all(h is not None for h in self._chroma_hist):
            # a new chord ARRIVING, compared with both 1 and 2 beats back: a snare's tone on 2 and 4
            # is new vs the beat before but not vs two beats before; a bar's new chord is new vs both
            a1 = float(np.maximum(spec - self._chroma_hist[-1], 0).sum())
            a2 = float(np.maximum(spec - self._chroma_hist[-2], 0).sum())
            harm = min(a1, a2)
        self._chroma_hist.append(spec)
        if spec is not None:
            self._bar_chroma.append(spec)
        dlow = max(0.0, low - self._prev_low) if self._prev_low is not None else 0.0
        self._prev_low = low
        bt = self.clock.time_of_beat(beat)
        near = [x.flux for x in self._recent_frames if bt - 0.05 <= x.t <= bt + 0.08]
        peak = math.log1p(max(near)) if near else 0.0
        for k_, v in (("harm", harm), ("dlow", dlow), ("peak", peak)):
            self._ema[k_] = 0.97 * self._ema[k_] + 0.03 * v
        accent = (harm / (self._ema["harm"] + 1e-6) + 0.75 * dlow / (self._ema["dlow"] + 1e-6)
                  + 0.25 * peak / (self._ema["peak"] + 1e-6))
        if self._n_beats > 2:
            self._down_acc *= 0.97          # ~30 beats of memory: old evidence (before the grid locked) fades
            self._down_acc[beat % ACC] += accent
        events += self._update_meter_and_downbeat()

        pos = self.clock.position(beat)
        self._song_rms.append(rms)
        # a "drop" with no kick on the beats after it was a one-off hit: go back
        if self._drop_watch is not None and beat > self._drop_watch[0]:
            d_beat, prev, before = self._drop_watch
            later = [x for x in self._beats if d_beat < x[0] <= d_beat + 3]
            if any(x[5] for x in later):
                self._drop_watch = None
            elif beat >= d_beat + 3:
                self._drop_watch = None
                st = self.state
                # undo the phrase lock-in it made too
                self.clock.downbeat_offset, self.clock.phrase_offset, self.anchored = before
                pos = self.clock.position(beat)
                st.section, st.section_since_bar, st.last_drop_beat = prev, pos.bar, None
                self._disagree = 0
                self._skip_bar = pos.bar          # that bar's lone kick doesn't make it a groove
                events += [("drop_cancel", d_beat), ("section", prev, pos.bar)]
        # early call at the top of a phrase: the kick is gone on the ONE -> breakdown now
        ref = self._ref_low()
        if (pos.beat_in_bar == 0 and pos.bar_in_phrase == 0 and ref is not None
                and self.state.section == GROOVE and not kick and low < ref - 6.0
                and len(self._bars) >= 4 and rms > float(np.median(self._rms_hist)) - 25):
            self.state.section = BREAKDOWN
            self.state.section_since_bar = pos.bar
            self._early_bar = pos.bar
            self._fill_guard = pos.bar
            events.append(("section", BREAKDOWN, pos.bar))
        if pos.beat_in_bar == self.clock.beats_per_bar - 1:
            events += self._close_bar(pos.bar)
        return events

    def _fold(self, m: int) -> np.ndarray:
        return np.array([self._down_acc[p::m].mean() for p in range(m)])

    def meter_scores(self) -> dict:
        out = {}
        for m in (3, 4):
            f = self._fold(m)
            out[m] = float((f.max() - f.mean()) / (f.mean() + 1e-9))
        return out

    def _update_meter_and_downbeat(self) -> list:
        events = []
        if self._n_beats < 24:
            return events
        c = self.clock
        if self.meter_mode == "auto" and not c.meter_locked:
            sc = self.meter_scores()
            best = max(sc, key=sc.get)
            other = 7 - best
            favoured = best != c.beats_per_bar and sc[best] > 0.3 and sc[best] > 1.5 * sc[other]
            # votes build up while the other meter keeps winning and leak away when it doesn't
            if favoured and self._meter_candidate in (None, best):
                self._meter_candidate = best
                self._meter_votes += 1
            else:
                self._meter_votes = max(0, self._meter_votes - 1)
                if self._meter_votes == 0:
                    self._meter_candidate = None
            if self._meter_votes >= 8:
                c.set_meter(best, lock=False)
                if not c.downbeat_locked:
                    c.downbeat_offset = int(np.argmax(self._fold(best)))
                self._meter_votes = 0
                self._meter_candidate = None
                events.append(("meter", best))
        if self.auto_downbeat and not c.downbeat_locked:
            f = self._fold(c.beats_per_bar)
            j = int(np.argmax(f))
            # once the ONE is anchored (song start, a drop, the kick coming in), only clear,
            # lasting evidence may move it: fills and stabs must not make it wander
            need, hold = (2.0, 4 * c.beats_per_bar) if self.anchored else (1.3, 1)
            if f[j] > need * np.median(f) and j != c.downbeat_offset % c.beats_per_bar:
                self._db_votes = self._db_votes + 1 if self._db_candidate == j else 1
                self._db_candidate = j
                if self._db_votes >= hold:
                    c.downbeat_offset = j
                    self._db_votes = 0
                    events.append(("downbeat_auto", j))
            else:
                self._db_votes = 0
        return events

    def _fingerprint(self, bar: int, bs: BarStats) -> list:
        """Feed this bar to the song tracker; a DJ blend into a new song shows up here."""
        c, s = self.clock, self.state
        chroma, self._bar_chroma = self._bar_chroma, []
        if bs.rms_db < SILENCE_DB:
            return []
        first = bar * c.beats_per_bar + c.downbeat_offset
        t0, t1 = c.time_of_beat(first), c.time_of_beat(first + c.beats_per_bar)
        fr = [f for f in self._recent_frames if t0 <= f.t < t1]
        if len(fr) < 8:
            return []
        harmony = np.mean(chroma, axis=0) if chroma else None
        # rhythm: where in the bar the kick and the rest of the percussion hit (16ths)
        steps = 4 * c.beats_per_bar
        rhythm = np.zeros(2 * steps)
        for f in fr:
            k = int((c.beat_at(f.t) - first) / c.beats_per_bar * steps) % steps
            rhythm[k] += f.low_flux
            rhythm[steps + k] += max(f.flux - f.low_flux, 0.0) / 50.0
        bands = [f.bands for f in fr if f.bands is not None]
        sound = (np.mean(bands, axis=0) - np.mean(bands)) if bands else None
        self.bar_log.append((bar, bs.low_db, bs.high_db, bs.rms_db, harmony, bs.kick))
        if len(self.bar_log) > 6000:
            cut = len(self.bar_log) - 4000
            del self.bar_log[:cut]
            self._song_i = max(0, self._song_i - cut)
        began = self.songs.on_bar(bar, harmony, rhythm, sound, bs.kick, c.phrase_offset)
        if began is not None:
            # a new song came in under the old one: it owns the bars from where it began
            self._song_i = next((i for i in range(len(self.bar_log) - 1, -1, -1)
                                 if self.bar_log[i][0] < began), -1) + 1
            s.track = None
            if self.library is not None:
                self.library.forget()
        if self.library is not None:
            s.track = self.library.follow(self.bar_log[self._song_i:], self.clock.bpm, bar)
        key, conf = self.songs.key()
        s.key = key if conf > 0.2 else s.key
        s.change_score = self.songs.score
        if began is None:
            return []
        # a new song came in under the old one: same tempo and grid (the DJ beatmatched),
        # but its own song clock, level and drop history
        s.song_number = self.songs.count
        s.song_start_t = c.time_of_beat(began * c.beats_per_bar + c.downbeat_offset)
        self._song_rms = []
        if s.winding_down:
            # heard while the last song was winding down: an outro thinning out sounds like a new
            # song too. Stay wound down until the energy actually comes back.
            self._wind_carry = True
        else:
            self._song_bars = []
        s.last_drop_beat = None
        s.drop_expected_beat = None
        key, _ = self.songs.key()
        s.key = key
        return [("song_change", began, s.song_start_t)]

    def _close_bar(self, bar: int) -> list:
        beats = [x for x in self._beats if self.clock.position(x[0]).bar == bar]
        if len(beats) < 2:
            return []
        kick_beats = sum(1 for x in beats if x[5])
        bs = BarStats(bar,
                      float(np.mean([x[1] for x in beats])),
                      float(np.mean([x[2] for x in beats])),
                      float(np.mean([x[3] for x in beats])),
                      float(np.mean([x[4] for x in beats])),
                      # 2+ kicks in 4/4 (half-time has 2); in 3/4 the kick may only be on the ONE
                      kick=kick_beats >= (2 if self.clock.beats_per_bar >= 4 else 1))
        self._bars.append(bs)
        self._song_bars.append(bs)
        s = self.state
        events = self._fingerprint(bar, bs)
        if bar < s.section_since_bar:
            return events          # a bar from before the kick/drop the fast path already heard
        if bs.rms_db < -60 or (len(self._rms_hist) > 32 and bs.rms_db < np.median(self._rms_hist) - 25):
            return events          # silence or a fade-out tail (end of a file, a gap): not a breakdown

        # energy 0..1 against the set so far
        if len(self._rms_hist) > 16:
            lo, hi = np.percentile(self._rms_hist, [10, 95])
            s.energy = float(np.clip((bs.rms_db - lo) / max(hi - lo, 1e-6), 0, 1))

        # trend only over the current kick-less run, so the groove before it doesn't count
        run = []
        for b in reversed(self._bars):
            if not b.kick:
                run.append(b)
            else:
                break
        full_run = run[::-1]
        run = full_run[-4:]
        rising = falling = False
        if len(run) >= 2:
            x = np.arange(len(run))
            hs = [b.high_db for b in run]
            os_ = [b.onsets for b in run]
            rs = [b.rms_db for b in run]
            slope_h, slope_o, slope_r = (np.polyfit(x, v, 1)[0] for v in (hs, os_, rs))
            whole = full_run        # the whole kick-less stretch, not just the last 4 bars

            def climbs(v, slope, thr, attr, margin, need=0.66):
                # a real build climbs steadily to new highs; a chord progression just cycles
                ups = np.mean(np.diff(v) > 0)
                before = [getattr(b, attr) for b in whole[:-1]]
                return slope > thr and ups >= need and (not before or v[-1] > max(before) + margin)
            # highs only count once they're audible next to what the song usually has up there
            hi_floor = float(np.median([b.high_db for b in self._bars])) - 25.0
            jump = (hs[-1] - hs[-2] > 6.0 and hs[-1] > hi_floor) or (rs[-1] - rs[-2] > 3.0 and rs[-2] > -55)
            rising = jump or (len(run) >= 3 and hs[-1] > hi_floor and climbs(hs, slope_h, 0.6, "high_db", 2.0)) or (
                len(run) >= 4 and (climbs(os_, slope_o, 0.6, "onsets", 0.5, need=1.0)
                                   or climbs(rs, slope_r, 0.8, "rms_db", 0.5, need=1.0)))
            falling = slope_r < -0.8 and slope_o < -0.5
            s.build_strength = float(np.clip(max(slope_h / 3.0, slope_o / 2.0, slope_r / 3.0), 0, 1))
        else:
            s.build_strength = 0.0

        if len(self._bars) < 4 or (not s.kick_seen and len(self._song_bars) < 8):
            rising = False                   # the first bars of a song (or it fading in): not a build yet
        old = s.section
        c = self.clock
        P = c.phrase_bars
        bip = self.clock.position(bar * c.beats_per_bar + c.downbeat_offset).bar_in_phrase

        # what this bar sounds like on its own ...
        song_t = c.time_of_beat(bar * c.beats_per_bar + c.downbeat_offset) - (s.song_start_t or 0.0)
        song_med = float(np.median(self._song_rms)) if self._song_rms else bs.rms_db
        # a steady fade since the kick went (the kick dropping out is one step down, not a fade)
        recent = [b.rms_db for b in full_run[-4:]]
        fading = len(recent) >= 3 and np.polyfit(np.arange(len(recent)), recent, 1)[0] < -0.5 \
            and float(np.min(np.diff(recent))) > -4.0
        was_winding = s.winding_down
        s.winding_down = self._winding_down(song_t, was_winding, old)
        if bs.kick:
            s.kick_seen = True
            raw = GROOVE
        elif rising or (old == BUILD and not falling and s.build_bars < 32):
            raw = BUILD
        elif old == INTRO or (old == BUILD and not s.kick_seen):
            raw = INTRO                      # no kick yet in this song: still the intro
        elif s.kick_seen and (song_t > 90 and bs.rms_db < song_med - 8 and (fading or old == END)
                              or was_winding and fading):
            raw = END                        # the kick's gone and it's winding down: the outro
        else:
            raw = BREAKDOWN

        # ... and what the show commits to: a section holds for its phrase
        def commit(sec, at_bar, why):
            s.section, s.section_since_bar = sec, at_bar
            events.append(("section", sec, at_bar))

        held = self.hold_until_beat is not None and bar * c.beats_per_bar + c.downbeat_offset < self.hold_until_beat
        if held:
            self._disagree = 0                 # a person set this section: it holds until its moment
        elif getattr(self, "_skip_bar", None) is not None and bar <= self._skip_bar:
            pass                               # bars around a cancelled drop don't vote
        elif self._early_bar == bar and raw == GROOVE and old == BREAKDOWN:
            commit(GROOVE, bar, "the missing kick on the ONE was a one-off")
            self._disagree = 0
        elif old == DROP:
            if bar + 1 - s.section_since_bar >= P:          # the drop gets its whole phrase
                commit(GROOVE if raw in (GROOVE, DROP) else raw, bar + 1, "after the drop")
            self._disagree = 0
        elif raw == old or (old == END and raw == BREAKDOWN):
            self._disagree = 0
        else:
            self._disagree += 1
            if self._disagree == 1:
                self._disagree_start = bar
            at_top = bip == 0 or (raw == BUILD and bip == P // 2)
            if old in (INTRO, END) and raw == GROOVE:
                # the kick came in (and the fast path missed it): that's the top of a phrase,
                # unless it's been there since the song started
                commit(GROOVE, bar, "kick in")
                if song_t > 2 * c.beats_per_bar * c.period:
                    events += self._lock_in(bar * c.beats_per_bar + c.downbeat_offset)
                self._disagree = 0
            elif at_top and self._disagree == 1:
                commit(raw, bar, "phrase top")
                self._disagree = 0
            elif raw == END and old == BREAKDOWN and self._disagree >= 2:
                commit(END, bar, "fading out")    # an outro shows itself as it fades: no waiting for a phrase
                self._disagree = 0
            elif raw == BUILD and old in (BREAKDOWN, INTRO, END):
                # a build only shows itself a few bars in: take it as soon as it's clear, no re-phrasing
                commit(BUILD, bar, "build heard")
                self._disagree = 0
            elif self._disagree >= P // 2:
                # half a phrase of disagreement: our phrase grid is off. The change started at a top.
                start = self._disagree_start
                commit(raw, start, "re-phrased")
                if self.auto_phrase and not c.phrase_locked:
                    c.phrase_offset = start % P
                    events.append(("phrase_auto", c.phrase_offset))
                self._disagree = 0
        self._early_bar = None

        if s.section == BUILD:
            s.build_bars += 1
            next_beat = (bar + 1) * self.clock.beats_per_bar + self.clock.downbeat_offset
            target = self.clock.next_boundary_beat(next_beat - 1, self.clock.phrase_bars)
            s.drop_expected_beat = target
            s.drop_confidence = float(np.clip(0.3 + 0.1 * s.build_bars + 0.3 * s.build_strength, 0, 0.95))
            events.append(("drop_expected", target, s.drop_confidence))
        elif s.section in (BREAKDOWN, INTRO, END, WAITING):
            s.build_bars = 0
            s.drop_confidence = 0.0
            s.drop_expected_beat = None
        elif s.section == GROOVE:
            s.build_bars = 0
            s.drop_expected_beat = None
            s.drop_confidence = 0.0
        return events


# ---------------------------------------------------------------------------
# Live analyzer: features + tempo/phase following + structure
# ---------------------------------------------------------------------------

class LiveAnalyzer:
    def __init__(self, sr: int, clock: BeatClock, center_bpm: float = 128.0, meter: str | int = "auto"):
        self.sr = sr
        self.fps = sr / HOP
        self.clock = clock
        self.center_bpm = center_bpm
        self.fx = FeatureExtractor(sr)
        self.structure = StructureTracker(clock, meter)
        self.frames: deque[Frame] = deque(maxlen=int(self.fps * 10))
        self.follow_audio = True        # False when Link or a person drives the clock
        self.tempo_conf = 0.0
        self.phase_conf = 0.0
        self.level_db = -90.0
        self._since_update = 0
        self._bpm_candidate = None
        self._bpm_votes = 0
        self.auto_gain = True
        self._level_ref = -18.0
        self._gain_db = 0.0
        self.input_db = -120.0
        self._ierr = 0.0
        self._good_updates = 0
        self._settled = 0
        self._off_count = 0
        self._good_grid = None
        self._holding = False
        self.resync_requested = False

    def _agc(self, samples: np.ndarray) -> np.ndarray:
        """Bring a quiet input up to a working level (a line input can sit 30 dB down).
        Rises over ~2 s, falls back only over minutes, never boosts silence, at most +30 dB,
        so a breakdown still sounds quieter than a drop."""
        x = samples.mean(axis=1) if samples.ndim > 1 else samples
        if not len(x):
            return samples
        db = 10 * math.log10(float(np.mean(x.astype(np.float64) ** 2)) + 1e-12)
        self.input_db = db
        if db > -75:                                   # only real signal moves the reference
            # follow the LOUD parts: up within seconds, down only over minutes, so a breakdown
            # never gets turned up (the sections are told apart by how loud they are)
            tau = 2.0 if db > self._level_ref else 300.0
            a = len(x) / self.sr / tau
            self._level_ref += a * (db - self._level_ref)
        want = float(np.clip(-18.0 - self._level_ref, 0.0, 30.0))
        self._gain_db += 0.05 * (want - self._gain_db)  # glide, no steps
        return samples * (10 ** (self._gain_db / 20)) if self._gain_db > 0.1 else samples

    def feed(self, samples: np.ndarray, t0: float) -> list:
        events = []
        if self.auto_gain:
            samples = self._agc(samples)
        for f in self.fx.feed(samples, t0):
            self.frames.append(f)
            self.level_db = f.rms_db
            self._since_update += 1
            if self._since_update >= int(self.fps / 4):
                self._since_update = 0
                events += self._update_grid(f.t)
            ev = self.structure.on_frame(f)
            for e in ev:
                if e[0] == "song_start":
                    # a new song: its tempo isn't known yet (unless Link or a person set it)
                    self._good_updates = 0
                    self._settled = 0
                    self._good_grid = None
                    self._ierr = 0.0
                    self._bpm_votes = 0
            events += ev
        return events

    def _update_grid(self, t_now: float) -> list:
        events = []
        if not self.follow_audio or len(self.frames) < self.fps * 4:
            return events
        st = self.structure.state
        if not st.song_active:
            return events   # nothing playing: hold the grid where it is
        if st.kick_seen and st.section in (BREAKDOWN, BUILD, END):
            # no kick to follow: snare rolls and hats would drag the phase. A track doesn't
            # change tempo in a breakdown, so hold the grid until the kick is back - the last
            # grid the kicks agreed with, not whatever a fill bar just did to it.
            if not self._holding and self._good_grid is not None:
                anchor, bpm, trim = self._good_grid
                clk = self.clock
                clk.bpm = bpm
                clk.anchor = anchor + (clk.phase_trim - trim)   # keep any nudge made since
            self._holding = True
            return events
        self._holding = False
        fr = list(self.frames)
        # only listen to this song (not the silence before it)
        start = self.structure.state.song_start_t or 0.0
        fr = [x for x in fr if x.t >= start]
        if len(fr) < self.fps * 3:
            return events
        env = onset_signal(np.array([x.flux for x in fr]), np.array([x.low_flux for x in fr]))
        c = self.clock
        low_pow = 10 ** (np.array([x.low_db for x in fr]) / 10)
        if not c.tempo_locked:
            bpm, conf = estimate_tempo(env, self.fps, self.center_bpm)
            bpm = disambiguate_tempo(bpm, low_pow, self.fps)
            self.tempo_conf = conf
            if bpm > 0 and conf > 0.15 and abs(bpm - c.bpm) / c.bpm > 0.015:
                # a real tempo change: needs clear rhythm and has to hold for about a second,
                # so a breakdown with no beat can't drag the grid off
                if conf > 0.35 and self._bpm_candidate and abs(bpm - self._bpm_candidate) / bpm < 0.01:
                    self._bpm_votes += 1
                else:
                    self._bpm_candidate, self._bpm_votes = bpm, 1
                if self._bpm_votes >= 4 and self._settled >= 4 and st.kick_seen:
                    # locked on: a new tempo has to prove itself on the kicks. A build into a drop
                    # fools the estimate for a few seconds; tempos don't change on a drop.
                    recent = low_pow[-int(self.fps * 4):]
                    just_dropped = st.last_drop_beat is not None and \
                        t_now - c.time_of_beat(st.last_drop_beat) < 3.0
                    kicks = float(recent.max()) > 4 * float(np.median(recent))
                    if just_dropped or (kicks and (kick_fit(recent, self.fps, bpm, hit_rate=True) < 0.8
                                                   or kick_fit(recent, self.fps, c.bpm, hit_rate=True) >= 0.6)):
                        self._bpm_votes = 0
                if self._bpm_votes >= 4:
                    c.set_bpm(bpm, t_now)
                    self._bpm_votes = 0
                    self._good_updates = 0
                    self._ierr = 0.0
            elif bpm > 0 and conf > 0.15:
                self._bpm_votes = 0
                if self._settled < 4:
                    c.set_bpm(0.8 * c.bpm + 0.2 * bpm, t_now)  # still locking on: ease toward what we hear
                # once settled, fine tempo comes from the beat timing itself (below), which is far
                # more precise than this estimate's 0.05 BPM steps
        bt, pconf = estimate_phase(env, self.fps, c.bpm, fr[-1].t, low_pow=low_pow)
        self.phase_conf = pconf
        self.structure.state.grid_conf = 1.0 if c.tempo_locked else float(np.clip((pconf - 1.0) / 2.5, 0, 1))
        if pconf > 2.0:
            # follow the beat, keeping a person's nudge (phase_trim) on top of what we hear
            b = c.beat_at(bt - ONSET_LAG + c.phase_trim)
            err = (b - round(b)) * c.period              # +: the music's beats land later than the grid
            if self.resync_requested:
                c.anchor += err
                self.resync_requested = False
                self._ierr = 0.0
            else:
                # lock on fast, then hold steady: big steps until settled, small steps after;
                # clearly off for over a second (e.g. a new song) -> big steps again
                if abs(err) > 0.04:
                    self._off_count += 1
                else:
                    self._off_count = 0
                    self._settled = min(self._settled + 1, 8)
                if self._off_count >= 5:
                    self._settled = 0
                if self._settled >= 4:
                    c.anchor += float(np.clip(0.25 * err, -0.008, 0.008))
                    if not c.tempo_locked and abs(err) < 0.04:
                        # a steady lean means the tempo is a hair off (it shows as drift through
                        # breakdowns, where the grid is held): trim it, very gently
                        c.set_bpm(c.bpm - float(np.clip(2.0 * err, -0.003, 0.003)), t_now)
                else:
                    c.anchor += 0.5 * err
            self._good_updates += 1
            # remember a grid the kicks agree with (to hold through the next breakdown)
            recent = low_pow[-int(self.fps * 2):]
            if self._settled >= 4 and float(recent.max()) > 4 * float(np.median(recent)):
                if kick_fit(recent, self.fps, c.bpm, hit_rate=True) >= 0.8 and abs(err) < 0.02:
                    self._good_grid = (c.anchor, c.bpm, c.phase_trim)
            if self._good_updates >= 6:
                events += self.structure.anchor_to_song_start()
        else:
            self._good_updates = 0
        return events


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
    songs: list[int] = field(default_factory=list)   # bars where a new song began (blends included)
    bar_log: list = field(default_factory=list)      # per-bar sound, as the live tracker hears it


def analyze_track(samples: np.ndarray, sr: int, center_bpm: float = 128.0,
                  bpm: float | None = None, first_downbeat: float | None = None,
                  phrase_bars: int = 8, meter: str | int = "auto") -> TrackAnalysis:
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
        lp = 10 ** (np.array([f.low_db for f in frames]) / 10)
        bpm = disambiguate_tempo(bpm, lp[: int(fps * 60)] if len(lp) > fps * 60 else lp, fps)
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
    ph = (ph + best_kick_shift(low_pow, ph + k * period, period, env)) % period
    t0 = frames[0].t if frames else 0.0
    first_beat = t0 + ph / fps
    clock = BeatClock(bpm=bpm, anchor=first_beat, phrase_bars=phrase_bars)
    clock.tempo_locked = True
    if first_downbeat is not None:
        clock.mark_phrase(first_downbeat)
    st = StructureTracker(clock, meter)
    st.fresh_grid_per_song = False          # a phrase start you typed in holds for the whole file
    for f in frames:
        for e in st.on_frame(f):
            if e[0] == "song_start":
                st.anchor_to_song_start()      # offline the grid is known from the start
    # second pass with the meter/downbeat/phrase it settled on, so early bars are labelled right
    clock.downbeat_locked = clock.phrase_locked = clock.meter_locked = True
    st = StructureTracker(clock, clock.beats_per_bar)
    st.fresh_grid_per_song = False
    events = []
    for f in frames:
        events += st.on_frame(f)
    sections = [(e[2], e[1]) for e in events if e[0] == "section"]
    songs = [e[1] for e in events if e[0] == "song_change"]
    cancelled = {e[1] for e in events if e[0] == "drop_cancel"}
    drops = [e[1] for e in events if e[0] == "drop" and e[1] not in cancelled]
    return TrackAnalysis(bpm=bpm, first_beat=first_beat, duration=len(samples) / sr,
                         clock=clock, bars=list(st._bars), sections=sections,
                         drops=drops, events=events, songs=songs, bar_log=list(st.bar_log))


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
