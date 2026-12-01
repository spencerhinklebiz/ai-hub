"""Ableton Link.

follow  the beat clock takes tempo, phase and the bar from Link (Ableton is the boss)
lead    the beat clock (from the audio) drives Link, so Resolume, Lightkey and
        Ableton lock to what the assistant hears
off
"""
from __future__ import annotations

import logging
import time

log = logging.getLogger("ldvj.link")

try:
    import aalink
except Exception:  # pragma: no cover
    aalink = None


class LinkSync:
    def __init__(self, mode: str = "off", quantum: int = 4):
        self.mode = mode
        self.quantum = quantum
        self.link = None
        self.status = "off"
        self._last_force = 0.0
        self.base_offset = 0      # where Link says the ONE is
        self.shift = 0            # a person's correction on top of Link's bar

    @property
    def available(self) -> bool:
        return aalink is not None

    def start(self, bpm: float) -> None:
        if aalink is None:
            self.status = "unavailable (pip install aalink)"
            return
        try:
            try:
                self.link = aalink.Link(bpm)
            except TypeError:
                import asyncio
                self.link = aalink.Link(bpm, asyncio.get_running_loop())
            self.link.quantum = self.quantum
            self.link.enabled = self.mode != "off"
            self.status = "on"
        except Exception as e:
            self.status = f"error: {e}"
            log.warning("Link failed: %s", e)

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        if self.link is not None:
            self.link.enabled = mode != "off"

    def info(self) -> dict:
        if self.link is None or self.mode == "off":
            return {"mode": self.mode, "status": self.status, "peers": 0, "tempo": None}
        return {"mode": self.mode, "status": self.status, "peers": self.link.num_peers,
                "tempo": round(self.link.tempo, 2)}

    def sync(self, clock, now: float) -> None:
        """Call often (every few ms is fine). `now` is time.monotonic()."""
        if self.link is None or self.mode == "off":
            return
        if self.mode == "follow":
            if self.link.num_peers == 0:
                return
            bpm = float(self.link.tempo)
            beat = float(self.link.beat)
            phase = float(self.link.phase)
            clock.bpm = bpm
            clock.anchor = now - beat * 60.0 / bpm
            # Link's bar (phase 0) is the ONE, unless a person shifted it on purpose
            self.base_offset = round(beat - phase) % clock.beats_per_bar
            clock.downbeat_offset = (self.base_offset + self.shift) % clock.beats_per_bar
            clock.tempo_locked = True
        elif self.mode == "lead":
            if abs(self.link.tempo - clock.bpm) > 0.02:
                self.link.tempo = clock.bpm
            # keep Link's bar lined up with our ONE
            ours = clock.beat_at(now) - clock.downbeat_offset
            d = (float(self.link.beat) - ours) % self.quantum
            if d > self.quantum / 2:
                d -= self.quantum
            if abs(d * 60.0 / clock.bpm) > 0.025 and time.monotonic() - self._last_force > 2.0:
                self.link.force_beat(ours)
                self._last_force = time.monotonic()
