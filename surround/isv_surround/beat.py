"""Beat clock, automatic tempo tracking, and drop/breakdown detection.

The clock runs in 'output time': beat 0.0 lines up with what the speakers
play, not with what arrives at the inputs. Sources: auto (tracked from the
master), manual/tap, MIDI clock, or external beats over OSC (for example
from the LD/VJ Assistant)."""
from __future__ import annotations

import collections
import math

import numpy as np


class TempoTracker:
    def __init__(self, rate_hz: float, seconds: float = 8.0, lo: float = 80.0, hi: float = 180.0):
        self.rate = rate_hz
        self.hist = collections.deque(maxlen=int(seconds * rate_hz))
        self.lo, self.hi = lo, hi
        self.bpms = np.arange(lo, hi + 0.01, 0.25)
        prior_center = math.log2(125.0)
        self.prior = np.exp(-0.5 * ((np.log2(self.bpms) - prior_center) / 0.45) ** 2)
        self.count = 0

    def push(self, values: list[float]) -> None:
        self.hist.extend(values)
        self.count += len(values)

    def estimate(self):
        """Returns (bpm, beat_age_hops, confidence) or None. beat_age_hops is how
        many hops ago the most recent beat happened (in input time)."""
        if len(self.hist) < self.hist.maxlen * 0.5:
            return None
        env = np.asarray(self.hist, dtype=float)
        env = env - np.convolve(env, np.ones(16) / 16, mode="same")
        env = np.maximum(env, 0)
        if env.std() < 1e-9:
            return None
        n = len(env)
        spec = np.fft.rfft(env, 2 * n)
        ac = np.fft.irfft(spec * np.conj(spec))[:n]
        ac /= ac[0] + 1e-12
        lags = 60.0 * self.rate / self.bpms
        lag_idx = np.arange(n)

        def at(l):
            return np.interp(l, lag_idx, ac)

        score = (at(lags) + 0.5 * at(2 * lags) + 0.25 * at(4 * lags)) * self.prior
        best = int(np.argmax(score))
        bpm = float(self.bpms[best])
        conf = float(at(lags[best]))
        period = lags[best]
        # phase: which offset makes a comb of beats line up with the onsets
        p_int = int(round(period))
        k = max(int((n - 1) // period), 1)
        best_phi, best_s = 0, -1.0
        for phi in range(p_int):
            idx = (n - 1 - phi - np.arange(k) * period).astype(int)
            idx = idx[idx >= 0]
            s = float(np.sum(env[idx]) + 0.5 * np.sum(env[np.clip(idx - 1, 0, n - 1)]) + 0.5 * np.sum(env[np.clip(idx + 1, 0, n - 1)]))
            if s > best_s:
                best_s, best_phi = s, phi
        return bpm, best_phi, conf


class DropDetector:
    """Watches bass energy. A long quiet stretch is a breakdown; the bass
    coming back after one is a drop."""

    def __init__(self, rate_hz: float):
        self.rate = rate_hz
        self.short = 0.0
        self.full = 1e-9
        self.quiet_hops = 0
        self.in_breakdown = False
        self.cooldown = 0
        self.a_short = 1 - math.exp(-1 / (0.35 * rate_hz))
        self.full_decay = math.exp(-1 / (25.0 * rate_hz))

    def push(self, energies: list[float]) -> list[str]:
        events = []
        for e in energies:
            self.short += self.a_short * (e - self.short)
            self.full = max(self.short, self.full * self.full_decay)
            if self.cooldown > 0:
                self.cooldown -= 1
            if self.short < 0.12 * self.full:
                self.quiet_hops += 1
                if not self.in_breakdown and self.quiet_hops > 2.0 * self.rate:
                    self.in_breakdown = True
                    events.append("breakdown")
            else:
                if self.in_breakdown and self.short > 0.5 * self.full and self.cooldown == 0:
                    events.append("drop")
                    self.cooldown = int(12 * self.rate)
                    self.in_breakdown = False
                if self.short > 0.3 * self.full:
                    self.quiet_hops = 0
        return events


class BeatClock:
    def __init__(self, sr: int, hop: int, latency: int, bpm: float = 126.0, source: str = "auto"):
        self.sr, self.hop, self.latency = sr, hop, latency
        self.bpm = bpm
        self.beat = 0.0  # beat position at the start of the next block
        self.t = 0  # output-time samples processed
        self.source = source
        self.tracker = TempoTracker(sr / hop)
        self.drops = DropDetector(sr / hop)
        self.hops_since_est = 0
        self.confidence = 0.0
        self.taps: list[int] = []
        self.midi_ticks: list[int] = []
        self.tick_count = 0
        self.bar_offset = 0  # which beat number counts as beat 1 of the bar
        self.onset_offset = 1.0  # hops; calibrated against the demo kick (tests/test_beat.py)

    # -- external control -------------------------------------------------
    def set_bpm(self, bpm: float) -> None:
        self.bpm = float(np.clip(bpm, 40, 220))

    def tap(self) -> None:
        now = self.t
        self.taps = [t for t in self.taps if now - t < 2.5 * self.sr] + [now]
        if len(self.taps) >= 2:
            iv = np.diff(self.taps)
            self.set_bpm(60.0 * self.sr / float(np.mean(iv[-4:])))
        self.beat = float(round(self.beat))
        if self.source == "auto":
            self.source = "manual"

    def external_beat(self, beat_in_bar: int | None = None, bpm: float | None = None) -> None:
        if bpm:
            self.set_bpm(bpm)
        nearest = round(self.beat)
        self.beat += (nearest - self.beat) * 0.8
        if beat_in_bar is not None:
            self.bar_offset = (int(nearest) - int(beat_in_bar)) % 4

    def midi_tick(self) -> None:
        self.midi_ticks = (self.midi_ticks + [self.t])[-25:]
        self.tick_count += 1
        if len(self.midi_ticks) >= 25:
            span = self.midi_ticks[-1] - self.midi_ticks[0]
            if span > 0:
                self.set_bpm(60.0 * self.sr * 24 / span)
        if self.tick_count % 24 == 0 and self.source == "midi":
            self.beat = float(round(self.beat))

    def midi_start(self) -> None:
        self.tick_count = 0
        self.beat = 0.0
        self.bar_offset = 0

    def set_downbeat(self) -> None:
        self.bar_offset = int(round(self.beat)) % 4

    # -- per block ----------------------------------------------------------
    def update(self, flux: list[float], low_energy: list[float]) -> list[dict]:
        events = []
        self.tracker.push(flux)
        self.hops_since_est += len(flux)
        if self.source == "auto" and self.hops_since_est >= 24:
            self.hops_since_est = 0
            est = self.tracker.estimate()
            if est:
                bpm, age_hops, conf = est
                self.confidence = conf
                if conf > 0.15:
                    if abs(bpm - self.bpm) > 3.0:
                        self.bpm = bpm
                    else:
                        self.bpm += 0.2 * (bpm - self.bpm)
                    # most recent beat in output time
                    age = (age_hops + self.onset_offset) * self.hop - self.latency - len(flux) * self.hop
                    target_phase = (age / self.sr) * self.bpm / 60.0
                    err = (target_phase - (self.beat % 1.0) + 0.5) % 1.0 - 0.5
                    self.beat += 0.25 * err
        for ev in self.drops.push(low_energy):
            events.append({"type": ev})
            if ev == "drop":
                self.bar_offset = int(math.ceil(self.beat)) % 4
        return events

    def advance(self, n: int) -> tuple[np.ndarray, list[dict]]:
        inc = self.bpm / 60.0 / self.sr
        beats = self.beat + inc * np.arange(n)
        events = []
        b0 = math.floor(self.beat)
        b1 = math.floor(self.beat + inc * n)
        for b in range(b0 + 1, b1 + 1):
            in_bar = (b - self.bar_offset) % 4
            events.append({"type": "beat", "beat": b, "in_bar": in_bar + 1, "bpm": round(self.bpm, 2)})
        self.beat += inc * n
        self.t += n
        return beats, events

    def bar_pos(self, beat: float) -> float:
        return beat - self.bar_offset
