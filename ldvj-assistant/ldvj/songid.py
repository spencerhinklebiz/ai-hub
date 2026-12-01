"""Which song is playing: spotting the switch when a DJ blends from one track into the next.

Each song gets a fingerprint, built bar by bar:
  harmony  12 pitch classes, noise floor removed               - groove bars (the key display uses every bar)
  rhythm   16th-note pattern of kick and of hats/percussion  - groove bars
  sound    coarse spectral shape                              - groove bars
Breakdowns and builds don't vote: their sound is meant to be different.

The last 8 bars are compared with the fingerprint. Each comparison is scored against how
much this song normally wanders, so a busy track and a minimal one are judged fairly.
When all of it together stays well outside the song's normal range for 4 bars in a row,
a new song is playing. The switch point is the bar the drift began, moved to the top of a
phrase if one is close (DJs mix on phrases).
"""
from __future__ import annotations

from collections import deque

import numpy as np

NOTES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
# Krumhansl-Kessler key profiles
MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])

PROFILE_BARS = 12      # bars it takes to learn a song's fingerprint
WINDOW = 8             # recent bars compared with it
STREAK = 4             # bars the difference has to hold
COOLDOWN = 24          # bars after a song starts before another switch can be called
THRESHOLD = 4.0        # combined score (in "normal wanders" of this song)
FLOORS = {"harmony": 0.003, "rhythm": 0.01, "sound": 0.003}   # smallest spread we believe
WEIGHTS = {"harmony": 1.0, "rhythm": 1.0, "sound": 0.7}


def _unit(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else v


def _cos_dist(a: np.ndarray, b: np.ndarray) -> float:
    return float(1.0 - np.dot(_unit(a), _unit(b)))


def estimate_key(chroma: np.ndarray) -> tuple[str, float]:
    """Best-matching key ('A min', 'F maj') and how clearly it wins (0..1)."""
    if chroma is None or not np.any(chroma):
        return "", 0.0
    c = chroma - chroma.mean()
    scores = []
    for i in range(12):
        for prof, name in ((MAJOR, "maj"), (MINOR, "min")):
            p = np.roll(prof, i) - prof.mean()
            scores.append((float(np.dot(c, p) / (np.linalg.norm(c) * np.linalg.norm(p) + 1e-12)),
                           f"{NOTES[i]} {name}"))
    scores.sort(reverse=True)
    best, second = scores[0], scores[1]
    return best[1], float(np.clip((best[0] - second[0]) * 5 + best[0] * 0.5, 0, 1))


CALIBRATE = 8          # bars after learning used to measure how much this song normally wanders


class _Part:
    """One part of the fingerprint: a reference, the recent bars, and how far it normally wanders.

    It learns the song first (PROFILE_BARS), then measures its normal spread (CALIBRATE bars),
    and after that only drifts very slowly, so a slow 16-bar crossfade can't sneak past it."""

    def __init__(self, name: str):
        self.name = name
        self.ref: np.ndarray | None = None
        self.learn: list[np.ndarray] = []
        self.recent: deque = deque(maxlen=WINDOW)
        self.cal: list[float] = []
        self.mean = 0.0
        self.std = 0.0

    def ready(self) -> bool:
        return self.ref is not None and len(self.cal) >= CALIBRATE

    def add(self, v: np.ndarray, settle: bool) -> float | None:
        """Add a bar; returns this part's score (how unusual the recent bars are), once calibrated."""
        if self.learn and len(self.learn[0]) != len(v) or self.ref is not None and len(self.ref) != len(v):
            self.__init__(self.name)          # the bar changed shape (3/4 <-> 4/4): learn it again
        self.recent.append(v)
        if self.ref is None:
            self.learn.append(v)
            if len(self.learn) >= PROFILE_BARS:
                self.ref = np.mean(self.learn, axis=0)
            return None
        d = _cos_dist(np.mean(self.recent, axis=0), self.ref)
        if len(self.cal) < CALIBRATE:
            self.cal.append(d)
            self.mean, self.std = float(np.mean(self.cal)), float(np.std(self.cal))
            return None
        z = (d - self.mean) / max(self.std, FLOORS[self.name])
        if settle and z < 1.5:
            # the song evolves a little over time: follow it, slowly
            self.ref = 0.99 * self.ref + 0.01 * v
            self.mean = 0.98 * self.mean + 0.02 * d
        return float(z)


class SongTracker:
    def __init__(self, phrase_bars: int = 8):
        self.phrase_bars = phrase_bars
        self.reset(None)
        self.count = 0           # songs heard so far

    def reset(self, start_bar: int | None, seed: list | None = None) -> None:
        self.parts = {k: _Part(k) for k in ("harmony", "rhythm", "sound")}
        self.key_chroma = np.zeros(12)
        self.start_bar = start_bar
        self.streak: list[int] = []
        self.score = 0.0
        self.history: deque = deque(maxlen=64)       # (bar, harmony, rhythm, sound, groove)
        for item in seed or []:
            self._learn(*item)

    def new_song(self, bar: int) -> None:
        self.count += 1
        self.reset(bar)

    def key(self) -> tuple[str, float]:
        return estimate_key(self.key_chroma)

    def _learn(self, bar, harmony, rhythm, sound, groove, settle=True) -> dict:
        z = {}
        if harmony is not None:
            # pitches only: take away the flat noise floor (hats, noise) before comparing
            h = np.clip(harmony - np.median(harmony), 0, None)
            if h.any():
                h = _unit(h)
                self.key_chroma = 0.95 * self.key_chroma + 0.05 * h if self.key_chroma.any() else h.copy()
                if groove:
                    z["harmony"] = self.parts["harmony"].add(h, settle)
        if groove and rhythm is not None:
            half = len(rhythm) // 2      # kick pattern and percussion pattern count equally
            r = np.concatenate([_unit(rhythm[:half]), _unit(rhythm[half:])])
            z["rhythm"] = self.parts["rhythm"].add(r, settle)
        if groove and sound is not None:
            z["sound"] = self.parts["sound"].add(sound, settle)
        return {k: v for k, v in z.items() if v is not None}

    def on_bar(self, bar: int, harmony, rhythm, sound, groove: bool, phrase_offset: int = 0) -> int | None:
        """Feed one bar. Returns the bar where a new song began, when it's sure one did."""
        self.history.append((bar, harmony, rhythm, sound, groove))
        suspect = bool(self.streak)
        z = self._learn(bar, harmony, rhythm, sound, groove, settle=not suspect)
        if not z or self.start_bar is None or bar - self.start_bar < COOLDOWN:
            self.score = 0.0
            return None
        # rhythm and sound only speak in groove bars; harmony speaks in every bar
        # it takes two kinds of evidence agreeing: the average of the two strongest parts
        top = sorted((WEIGHTS[k] * v for k, v in z.items()), reverse=True)[:2]
        total = sum(top) / len(top)
        self.score = float(total)
        if groove and total > THRESHOLD and len(z) >= 2:
            self.streak.append(bar)
        else:
            self.streak = []
        if len(self.streak) < STREAK:
            return None
        # the switch began a few bars before we were sure: where the drift started
        began = self.streak[0] - WINDOW // 2
        for b in sorted(range(began - 4, began + 5), key=lambda x: abs(x - began)):   # DJs mix on phrases
            if (b - phrase_offset) % self.phrase_bars == 0:
                began = b
                break
        seed = [h for h in self.history if h[0] >= began]
        self.count += 1
        self.reset(began, seed=[(*h, True) for h in seed])
        return began
