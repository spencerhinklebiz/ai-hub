"""Kinetic placement. Exact port of web/js/motion.js (checked against shared/motion_cases.json)."""
from __future__ import annotations

import math

M32 = 0xFFFFFFFF


def rand01(seed: int) -> float:
    x = ((seed & M32) * 2654435761) & M32
    x ^= x >> 13
    x = (x * 1274126177) & M32
    x ^= x >> 16
    return x / 4294967296


def card_motion(card_id, layout: str, motion: str):
    """(scale, dx, dy, rot): dx/dy are fractions of the text box, rot is radians clockwise on screen."""
    if motion != "kinetic":
        return 1.0, 0.0, 0.0, 0.0
    try:
        n = abs(int(float(card_id)))
    except (TypeError, ValueError):
        n = 0
    r1 = rand01(n * 3 + 1) * 2 - 1
    r2 = rand01(n * 3 + 2) * 2 - 1
    r3 = rand01(n * 3 + 3) * 2 - 1
    word = layout == "word"
    scale = 0.8 if word else 0.92
    room = (1 - scale) / 2
    return scale, r1 * room * 0.9, r2 * room * 0.9, r3 * (6 if word else 2.5) * math.pi / 180
