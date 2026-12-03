"""Port of web/js/layout.js. Keep the two identical (shared/layout_cases.json checks both)."""
from __future__ import annotations


BASELINE_SHIFT = 0.35
LINE_HEIGHT = 1.08
TEXT_HEIGHT = 1.0


def _compositions(n: int, parts: int):
    """Same order as the JS generator: first group size ascending, recursively."""
    if parts == 1:
        yield [n]
        return
    for first in range(1, n - parts + 2):
        for rest in _compositions(n - first, parts - 1):
            yield [first, *rest]


def layout_card(texts, layout, measure, box_w, box_h, scale=1.0, max_lines=4):
    n = len(texts)
    max_l = min(2, n) if layout == "word" else min(max_lines, n)
    widths = [measure(t) for t in texts]
    space = measure(" ")
    best = None
    for L in range(1, max(1, max_l) + 1):
        for comp in _compositions(n, L):
            i = 0
            max_w = 0.0
            groups = []
            for ln in comp:
                g, w = [], 0.0
                for k in range(ln):
                    if k:
                        w += space
                    g.append(i)
                    w += widths[i]
                    i += 1
                max_w = max(max_w, w)
                groups.append((g, w))
            h = (L - 1) * LINE_HEIGHT + TEXT_HEIGHT
            size = min(box_w / max(max_w, 1e-6), box_h / h)
            better = (best is None
                      or (size > best["size"] * 1.04 if L > best["L"] else size > best["size"] + 1e-9)
                      or (L == best["L"] and abs(size - best["size"]) <= 1e-9 and max_w < best["max_w"] - 1e-9))
            if better:
                best = {"size": size, "groups": groups, "L": L, "max_w": max_w}
    size = best["size"] * scale
    lines = []
    for k, (g, gw) in enumerate(best["groups"]):
        lw = gw * size
        x = -lw / 2
        words = []
        for m, wi in enumerate(g):
            if m:
                x += space * size
            words.append({"i": wi, "text": texts[wi], "x": x, "w": widths[wi] * size})
            x += widths[wi] * size
        lines.append({"y": (k - (best["L"] - 1) / 2) * LINE_HEIGHT * size, "w": lw, "words": words})
    return {"size": size, "lines": lines}


def apply_case(text: str, mode: str) -> str:
    if mode == "upper":
        return text.upper()
    if mode == "lower":
        return text.lower()
    return text


