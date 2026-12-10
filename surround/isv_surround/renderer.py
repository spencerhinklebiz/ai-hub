"""Distance-based amplitude panning (DBAP) over whatever speakers the layout
has. A position plus a spread gives one gain per speaker. No sweet spot is
assumed, which suits a dance floor where people move around."""
from __future__ import annotations

import numpy as np


class Renderer:
    def __init__(self, layout: dict, rolloff_db: float = 6.0):
        self.speakers = [s for s in layout["speakers"] if s.get("render") and s["role"] in ("main", "ring")]
        self.ids = [s["id"] for s in self.speakers]
        self.xy = np.array([s["pos"][:2] for s in self.speakers], dtype=float).reshape(-1, 2)
        self.n = len(self.speakers)
        self.a = rolloff_db / (20.0 * np.log10(2.0))
        span = np.ptp(self.xy, axis=0) if self.n else np.array([10.0, 10.0])
        self.scale = float(max(np.max(span), 1.0))
        # mains are slightly de-weighted so moving effects do not pile onto them
        self.weight = np.array([0.8 if s["role"] == "main" else 1.0 for s in self.speakers])
        angles = np.degrees(np.arctan2(self.xy[:, 0], self.xy[:, 1])) % 360 if self.n else np.array([])
        self.angles = angles

    def gains(self, x: float, y: float, spread: float = 0.2) -> np.ndarray:
        if self.n == 0:
            return np.zeros(0)
        blur = 0.25 + float(np.clip(spread, 0, 1)) ** 1.5 * self.scale * 1.5
        d = np.sqrt(np.sum((self.xy - np.array([x, y])) ** 2, axis=1) + blur * blur)
        g = self.weight / d ** self.a
        return g / np.sqrt(np.sum(g * g))

    def mix(self, sig: np.ndarray, g0: np.ndarray, g1: np.ndarray | None = None) -> np.ndarray:
        """(n_speakers, block) for a mono signal, ramping gains g0 -> g1."""
        if g1 is None or np.allclose(g0, g1):
            return g0[:, None] * sig[None, :]
        ramp = np.linspace(0.0, 1.0, sig.shape[0])
        return (g0[:, None] + (g1 - g0)[:, None] * ramp[None, :]) * sig[None, :]

    def index_of(self, speaker_id: str) -> int:
        return self.ids.index(speaker_id)
