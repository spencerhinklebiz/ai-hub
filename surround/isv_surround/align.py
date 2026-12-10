"""Auto-align: plays a sweep out of each speaker in turn, records it with a
measurement mic at the listening spot, and works out each speaker's arrival
time and level. Suggested trims make ring/far speakers land precedence_ms
after the mains, and sit at ring_level_db below them, at the mic."""
from __future__ import annotations

import numpy as np
from scipy import signal

from .rig import compute_alignment


def make_sweep(sr: int, dur: float = 1.5, f0: float = 40.0, f1: float = 16000.0, level: float = 0.25):
    """Exponential sine sweep and its inverse filter (Farina method)."""
    t = np.arange(int(dur * sr)) / sr
    R = np.log(f1 / f0)
    sweep = np.sin(2 * np.pi * f0 * dur / R * (np.exp(t * R / dur) - 1.0))
    fade = int(0.01 * sr)
    env = np.ones_like(sweep)
    env[:fade] = np.linspace(0, 1, fade)
    env[-fade:] = np.linspace(1, 0, fade)
    sweep *= env
    inv = sweep[::-1] * np.exp(-t * R / dur)
    inv /= np.max(np.abs(signal.fftconvolve(sweep, inv)))
    return sweep * level, inv / level


def impulse_response(recording: np.ndarray, inverse: np.ndarray) -> np.ndarray:
    ir = signal.fftconvolve(recording, inverse)
    return ir[len(inverse) - 1:]


def analyse(ir: np.ndarray, sr: int) -> dict:
    """Arrival = first peak within 6 dB of the strongest (direct sound beats
    a louder reflection). Level = energy in the 5 ms after the arrival."""
    env = np.abs(signal.hilbert(ir))
    peak = float(np.max(env)) + 1e-12
    first = int(np.argmax(env > peak * 0.5))
    lo = max(first - int(0.0005 * sr), 0)
    hi = first + int(0.0015 * sr)
    idx = lo + int(np.argmax(env[lo:hi])) if hi > lo else first
    w = ir[idx: idx + int(0.005 * sr)]
    level_db = 10 * np.log10(np.sum(w * w) + 1e-20)
    snr = 20 * np.log10(peak / (np.median(env) + 1e-12))
    return {"arrival_ms": idx / sr * 1000.0, "level_db": float(level_db), "snr_db": float(snr)}


def suggest(layout: dict, measured: dict) -> dict:
    """measured: {speaker_id: analyse()}. Returns {speaker_id: {delay_trim_ms, gain_trim_db, note}}."""
    base_layout = dict(layout)
    base_layout["speakers"] = [dict(s, delay_trim_ms=0.0, gain_trim_db=0.0) for s in layout["speakers"]]
    computed = compute_alignment(base_layout)
    prec = float(layout.get("precedence_ms", 10.0))
    mains = [s["id"] for s in layout["speakers"] if s["role"] == "main" and s["id"] in measured]
    if not mains:
        return {sid: {"delay_trim_ms": 0.0, "gain_trim_db": 0.0, "note": "No mains measured: nothing to align to."} for sid in measured}
    t_main = float(np.mean([measured[m]["arrival_ms"] for m in mains]))
    l_main = float(10 * np.log10(np.mean([10 ** (measured[m]["level_db"] / 10) for m in mains])))
    out = {}
    for s in layout["speakers"]:
        sid = s["id"]
        if sid not in measured:
            continue
        m = measured[sid]
        note = "" if m["snr_db"] > 20 else "Weak signal: check the mic and that this speaker is on."
        role = s["role"]
        if role == "main":
            want_delay = computed[sid]["delay_ms"]
            gain_trim = 0.0
        elif role == "sub":
            want_delay = max(0.0, t_main - m["arrival_ms"])
            gain_trim = 0.0
        else:
            want_delay = max(0.0, t_main - m["arrival_ms"] + prec)
            if role == "ring":
                want_level = float(layout.get("ring_level_db", -4.0))
                gain_trim = want_level - (m["level_db"] - l_main) - computed[sid]["gain_db"]
                gain_trim = float(np.clip(gain_trim, -12, 12))
            else:
                gain_trim = 0.0
        out[sid] = {"delay_trim_ms": round(want_delay - computed[sid]["delay_ms"], 2),
                    "gain_trim_db": round(gain_trim, 1), "note": note,
                    "arrival_ms": round(m["arrival_ms"], 2), "level_db": round(m["level_db"] - l_main, 1)}
    return out


class AlignRunner:
    """Driven by the engine's audio callback: emits the sweep on one output at
    a time and records the mic input."""

    def __init__(self, sr: int, speakers: list[dict], mic_index: int):
        self.sr = sr
        self.sweep, self.inv = make_sweep(sr)
        self.gap = int(0.9 * sr)
        self.speakers = [s for s in speakers if not s.get("mute")]
        self.mic = mic_index
        self.i = 0
        self.pos = 0
        self.rec: list[np.ndarray] = []
        self.recordings: dict = {}
        self.done = False

    @property
    def current(self):
        return self.speakers[self.i] if self.i < len(self.speakers) else None

    def step(self, mic_block: np.ndarray) -> tuple[str | None, np.ndarray]:
        """Returns (speaker_id, signal for that speaker's output)."""
        n = mic_block.shape[0]
        sp = self.current
        if sp is None:
            self.done = True
            return None, np.zeros(n)
        total = len(self.sweep) + self.gap
        out = np.zeros(n)
        k = np.arange(n) + self.pos
        live = k < len(self.sweep)
        out[live] = self.sweep[k[live]]
        self.rec.append(mic_block.copy())
        self.pos += n
        if self.pos >= total:
            self.recordings[sp["id"]] = np.concatenate(self.rec)
            self.rec = []
            self.pos = 0
            self.i += 1
        return sp["id"], out

    def results(self) -> dict:
        return {sid: analyse(impulse_response(rec, self.inv), self.sr) for sid, rec in self.recordings.items()}
