"""Beat clock: tempo, beat phase, downbeat and phrase position.

The clock is a pure model of musical time. It does not run on its own; callers
ask it "what beat is it at time t" and nudge it as better information arrives
(from audio analysis, Ableton Link, tap tempo, or the downbeat correction
button).
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class BeatPos:
    """Where a beat sits in the music."""

    beat: int            # absolute beat index
    time: float          # seconds (same time base as the clock)
    beat_in_bar: int     # 0..beats_per_bar-1 (0 is the ONE)
    bar: int             # absolute bar index
    bar_in_phrase: int   # 0..phrase_bars-1 (0 is the top of a phrase)
    phrase: int          # absolute phrase index
    bpm: float

    @property
    def is_downbeat(self) -> bool:
        return self.beat_in_bar == 0

    @property
    def is_phrase_start(self) -> bool:
        return self.beat_in_bar == 0 and self.bar_in_phrase == 0

    def label(self) -> str:
        """Where you are in the phrase: bar.beat, e.g. 8.4 (the last beat of an 8-bar phrase)."""
        return f"{self.bar_in_phrase + 1}.{self.beat_in_bar + 1}"

    def song_label(self) -> str:
        """Bar.beat counted from the start of the track, the way a DAW shows it (e.g. 33.1)."""
        return f"{self.bar + 1}.{self.beat_in_bar + 1}"


def countdown(beats_left: int, beats_per_bar: int = 4) -> str:
    """Bars.beats to go, counting down the way you'd call it: 3.4 3.3 3.2 3.1 2.4 ... 1.1.

    With 4 beats left in 4/4 it reads 1.4; on the last beat before the drop, 1.1.
    """
    if beats_left <= 0:
        return "0"
    bars = (beats_left - 1) // beats_per_bar + 1
    beat = (beats_left - 1) % beats_per_bar + 1
    return f"{bars}.{beat}"


class BeatClock:
    def __init__(self, bpm: float = 128.0, anchor: float = 0.0,
                 beats_per_bar: int = 4, phrase_bars: int = 8):
        self.bpm = float(bpm)
        self.anchor = float(anchor)          # time of beat 0
        self.beats_per_bar = beats_per_bar
        self.phrase_bars = phrase_bars
        self.downbeat_offset = 0             # beat index (mod bpb) that is the ONE
        self.phrase_offset = 0               # bar index (mod phrase_bars) that starts a phrase
        self.downbeat_locked = False         # True once a person corrected it
        self.phrase_locked = False
        self.tempo_locked = False            # True when the tempo came from a person or Link
        self.meter_locked = False            # True when a person set 3/4 or 4/4
        self.phase_trim = 0.0                # a person's nudge (s): the auto beat-follower keeps it
        self._taps: list[float] = []

    # ---- time <-> beats -------------------------------------------------
    @property
    def period(self) -> float:
        return 60.0 / self.bpm

    def beat_at(self, t: float) -> float:
        return (t - self.anchor) / self.period

    def time_of_beat(self, beat: float) -> float:
        return self.anchor + beat * self.period

    def position(self, beat: int) -> BeatPos:
        rel = beat - self.downbeat_offset
        bar = rel // self.beats_per_bar
        bib = rel % self.beats_per_bar
        prel = bar - self.phrase_offset
        return BeatPos(
            beat=beat,
            time=self.time_of_beat(beat),
            beat_in_bar=bib,
            bar=bar,
            bar_in_phrase=prel % self.phrase_bars,
            phrase=prel // self.phrase_bars,
            bpm=self.bpm,
        )

    def position_at(self, t: float) -> BeatPos:
        return self.position(math.floor(self.beat_at(t) + 1e-9))

    def bars_until_phrase_end(self, beat: int) -> float:
        """Bars from `beat` until the next phrase start (0 < x <= phrase_bars)."""
        p = self.position(beat)
        beats_into = p.bar_in_phrase * self.beats_per_bar + p.beat_in_bar
        beats_left = self.phrase_bars * self.beats_per_bar - beats_into
        return beats_left / self.beats_per_bar

    def next_boundary_beat(self, beat: int, bars: int) -> int:
        """First beat after `beat` that starts a block of `bars` bars, aligned to the phrase grid."""
        span = bars * self.beats_per_bar
        origin = self.downbeat_offset + self.phrase_offset * self.beats_per_bar
        k = math.floor((beat - origin) / span) + 1
        return origin + k * span

    # ---- adjustments ----------------------------------------------------
    def set_bpm(self, bpm: float, t: float) -> None:
        """Change tempo while keeping the beat count continuous at time t."""
        bpm = float(min(max(bpm, 40.0), 300.0))
        b = self.beat_at(t)
        self.bpm = bpm
        self.anchor = t - b * self.period

    def nudge(self, seconds: float, keep: bool = True) -> None:
        """Move the grid. keep=True: the auto beat-follower holds the new position instead of
        pulling the grid back to where it thinks the beat is."""
        self.anchor += seconds
        if keep:
            self.phase_trim += seconds

    def align_beat(self, observed_beat_time: float, gain: float = 1.0) -> float:
        """Pull the grid toward an observed beat. Returns the phase error (s)."""
        b = self.beat_at(observed_beat_time)
        err = (b - round(b)) * self.period          # +: observed beat is late vs grid
        self.anchor += gain * err
        return err

    def mark_downbeat(self, t: float) -> int:
        """The correction button: the beat nearest to t is the ONE."""
        b = round(self.beat_at(t))
        self.downbeat_offset = b % self.beats_per_bar
        self.downbeat_locked = True
        return b

    def mark_phrase(self, t: float) -> int:
        """The beat nearest to t is the top of a phrase (and the ONE)."""
        b = self.mark_downbeat(t)
        bar = (b - self.downbeat_offset) // self.beats_per_bar
        self.phrase_offset = bar % self.phrase_bars
        self.phrase_locked = True
        return b

    def set_meter(self, beats_per_bar: int, lock: bool = True) -> None:
        """3/4 or 4/4 (12/8 counts as 4/4). Keeps the current ONE where it is."""
        self.beats_per_bar = int(beats_per_bar)
        self.downbeat_offset %= self.beats_per_bar
        if lock:
            self.meter_locked = True

    def shift_downbeat(self, beats: int) -> None:
        self.downbeat_offset = (self.downbeat_offset + beats) % self.beats_per_bar
        self.downbeat_locked = True

    def shift_phrase(self, bars: int) -> None:
        self.phrase_offset = (self.phrase_offset + bars) % self.phrase_bars
        self.phrase_locked = True

    def tap(self, t: float) -> float | None:
        """Tap tempo. Returns new bpm once there are enough taps."""
        if self._taps and t - self._taps[-1] > 2.0:
            self._taps.clear()
        self._taps.append(t)
        self._taps = self._taps[-8:]
        if len(self._taps) < 4:
            return None
        intervals = [b - a for a, b in zip(self._taps, self._taps[1:])]
        intervals.sort()
        med = intervals[len(intervals) // 2]
        self.set_bpm(60.0 / med, t)
        self.align_beat(t)
        self.tempo_locked = True
        return self.bpm
