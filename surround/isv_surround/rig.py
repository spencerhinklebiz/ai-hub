"""Rig calculator: per-speaker delay and level, plus the low-frequency
coverage map (where subs/mains cancel). web/rig.js mirrors compute_alignment
so the page can plan a rig with no engine running; tests keep them equal."""
from __future__ import annotations

import math

import numpy as np


def _dist(a, b) -> float:
    return math.sqrt(sum((float(x) - float(y)) ** 2 for x, y in zip(a, b)))


def main_center(layout: dict) -> list[float]:
    mains = [s["pos"] for s in layout["speakers"] if s["role"] == "main"]
    if not mains:
        return [0.0, 0.0, 2.0]
    return [sum(p[i] for p in mains) / len(mains) for i in range(3)]


def compute_alignment(layout: dict) -> dict:
    """Returns {speaker_id: {"delay_ms", "gain_db", "note"}}.

    Mains: 0 ms (the time reference).
    Subs: aligned to the mains at the reference listening point.
    Ring/far, "tower" mode: delay = distance from the mains to the speaker,
      plus the precedence offset, so a listener standing next to that speaker
      still hears the mains first and localises the show to the stage.
    Ring/far, "reference" mode: aligned at the reference point + precedence.
    Trims (delay_trim_ms, gain_trim_db) are added last."""
    c = float(layout.get("speed_of_sound", 343.0))
    prec = float(layout.get("precedence_ms", 10.0))
    ref = layout.get("reference", [0, 0, 1.7])
    mode = layout.get("align_mode", "tower")
    mc = main_center(layout)
    mains = [s for s in layout["speakers"] if s["role"] == "main"]
    d_main_ref = (sum(_dist(s["pos"], ref) for s in mains) / len(mains)) if mains else _dist(mc, ref)
    out = {}
    for s in layout["speakers"]:
        role = s["role"]
        d_ref = _dist(s["pos"], ref)
        note = ""
        if role == "main":
            delay = 0.0
            gain = 0.0
        elif role == "sub":
            delay = max(0.0, (d_main_ref - d_ref) / c * 1000.0)
            gain = 0.0
            if (d_ref - d_main_ref) / c * 1000.0 > 2.0:
                note = "Sub is farther than the mains: move it forward or delay the mains by hand."
        else:
            if mode == "reference":
                delay = max(0.0, (d_main_ref - d_ref) / c * 1000.0 + prec)
            else:
                delay = _dist(mc, s["pos"]) / c * 1000.0 + prec
            if role == "far":
                gain = float(layout.get("far_level_db", 0.0))
            else:
                # level-match at the reference point, then sit below the mains
                comp = 20.0 * math.log10(max(d_ref, 0.5) / max(d_main_ref, 0.5))
                gain = float(layout.get("ring_level_db", -4.0)) + max(-6.0, min(6.0, comp))
        delay += float(s.get("delay_trim_ms", 0.0))
        gain += float(s.get("gain_trim_db", 0.0))
        out[s["id"]] = {"delay_ms": round(delay, 3), "gain_db": round(gain, 2), "note": note}
    return out


def lf_map(layout: dict, freq: float = 63.0, res: float = 0.5, include_mains: bool = True):
    """How well the low-frequency sources add up over the audience area at one
    frequency, including the alignment delays: 0 dB = full sum, strongly
    negative = cancellation (power alley). Returns (xs, ys, grid_db, report)."""
    c = float(layout.get("speed_of_sound", 343.0))
    (x0, y0), (x1, y1) = layout.get("audience", [[-6, -6], [6, 5]])
    xs = np.arange(x0, x1 + 1e-9, res)
    ys = np.arange(y0, y1 + 1e-9, res)
    X, Y = np.meshgrid(xs, ys)
    al = compute_alignment(layout)
    field = np.zeros_like(X, dtype=complex)
    total = np.zeros_like(X, dtype=float)
    k = 2 * math.pi * freq
    srcs = [s for s in layout["speakers"] if s["role"] == "sub" or (include_mains and s["role"] == "main")]
    for s in srcs:
        if s.get("mute"):
            continue
        px, py, pz = s["pos"]
        r = np.sqrt((X - px) ** 2 + (Y - py) ** 2 + (1.7 - pz) ** 2)
        t = r / c + al[s["id"]]["delay_ms"] / 1000.0
        amp = 10 ** (al[s["id"]]["gain_db"] / 20.0) / np.maximum(r, 1.0)
        if s["role"] == "main":
            amp = amp * 0.5  # mains carry less of the deep low end
        field += amp * s.get("polarity", 1) * np.exp(-1j * k * t)
        total += amp
    # coherence: 0 dB where every source adds up, very negative where they cancel.
    # Distance falloff is left out on purpose; this map is about cancellation.
    mag = 20 * np.log10((np.abs(field) + 1e-12) / (total + 1e-12))
    dead = float(np.mean(mag < -10.0)) if mag.size else 0.0
    report = {"freq": freq, "dead_zone_pct": round(dead * 100, 1), "spread_db": round(float(mag.max() - np.percentile(mag, 10)), 1),
              "warning": ("Cancellation zones over %.0f%% of the floor at %d Hz. Stack the low-frequency sources "
                          "together or keep them within a quarter wavelength (%.1f m)." % (dead * 100, freq, c / freq / 4))
              if dead > 0.08 else ""}
    return xs, ys, mag, report


def ring_geometry(layout: dict) -> dict:
    """Ellipse that the effects use for 'slots' (positions by angle)."""
    pts = [s["pos"] for s in layout["speakers"] if s.get("render") and s["role"] in ("main", "ring")]
    if not pts:
        return {"rx": 5.0, "ry": 5.0}
    rx = max(abs(p[0]) for p in pts)
    ry = max(abs(p[1]) for p in pts)
    return {"rx": max(rx, 1.0), "ry": max(ry, 1.0)}


def angle_pos(angle_deg: float, geom: dict, radius: float = 1.0) -> tuple[float, float]:
    """0 deg = front (stage), 90 = right, 180 = back, 270 = left."""
    a = math.radians(angle_deg)
    return geom["rx"] * radius * math.sin(a), geom["ry"] * radius * math.cos(a)
