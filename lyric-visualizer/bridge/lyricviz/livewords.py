"""Live words: turn transcribed words into on-screen cards (the same card format the control page sends).

Mirrors web/js/live.js (layout rules), analyze.js fontFor (fonts) and clean.js (clean mode), so heard words look
the same as lyrics played from the page. Words are paced by when they were sung, so a burst of confirmed words
still appears one after another, not all at once.
"""
from __future__ import annotations

import re
import time
import unicodedata

STOP = set(("a an the and or but so to of in on at by for from with as is am are was were be been "
            "i im ive id ill me my you youre your we our us he his him she her it its they them their this that "
            "do dont did not no if then than when just oh ooh ah yeah uh la na hey").split())

PACKS = {
    "Bold": ["Anton", "Inter", "Archivo Black"],
    "Editorial": ["Abril Fatface", "Playfair Display", "Abril Fatface"],
    "Street": ["Permanent Marker", "Bebas Neue", "Permanent Marker"],
    "Retro": ["Monoton", "Righteous", "Press Start 2P"],
    "Clean": ["Bebas Neue", "Oswald", "Inter"],
    "Handwritten": ["Pacifico", "Caveat", "Permanent Marker"],
    "Mono": ["Rubik Mono One", "Space Mono", "Rubik Mono One"],
    "Mixtape": ["Bungee", "Oswald", "Anton"],
}

ALL_FONTS = sorted({f for pack in PACKS.values() for f in pack})  # the 16 built-in fonts

PREFIXES = ("fuck", "motherfuck", "muthafuck", "shit", "bullshit", "bitch", "cunt", "nigg", "whore", "slut", "pussy",
            "pussies", "asshole", "bastard", "goddamn", "dickhead", "jackass", "cocksuck")
EXACT = {"ass", "asses", "dick", "dicks", "cock", "cocks", "hoe", "hoes", "damn", "fck", "fk", "sht", "btch", "tits",
         "titties", "fag", "fags", "faggot", "faggots", "retard", "retarded"}


def norm_word(w: str) -> str:
    s = unicodedata.normalize("NFKD", str(w).lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", s)


def is_explicit(text: str) -> bool:
    n = norm_word(text)
    return bool(n) and (n in EXACT or n.startswith(PREFIXES))


def mask(text: str) -> str:
    out, first = [], True
    for ch in text:
        if ch.isalpha():
            out.append(ch if first else "*")
            first = False
        else:
            out.append(ch)
    return "".join(out)


def _hash(n: int) -> int:
    x = ((n + 1) * 2654435761) & 0xFFFFFFFF
    x ^= x >> 13
    return x


def font_for(card: dict, style: dict, all_fonts: list[str]) -> str:
    mode = style.get("fontMode") or "pack"
    if mode == "single":
        return style.get("font") or "Anton"
    if mode == "shuffle":
        pool = style.get("shuffleSet") or all_fonts or ALL_FONTS
        key = card["id"] if card["layout"] == "word" else card["line"] * 7919
        return pool[_hash(key) % len(pool)]
    pack = PACKS.get(style.get("pack") or "Bold", PACKS["Bold"])
    return pack[0] if card["layout"] == "word" else pack[1]


class LiveCards:
    """add(words) queues heard words; tick() (call ~30x a second) releases them and returns events:
    ("card", card) for a new or grown card, ("word", i) to light word i, ("clear", None) after a silence."""

    def __init__(self, now=time.monotonic, all_fonts=None):
        self.now = now
        self.mode = "auto"  # auto | phrase | word | line
        self.max_words = 4
        self.clean = "off"  # off | mask | skip
        self.style: dict = {}
        self.all_fonts = all_fonts or []
        self.queue: list[tuple[float, str]] = []  # (release time, text)
        self.card: dict | None = None
        self.last_word_at = -1e9
        self.last_release = -1e9
        self.id = 200000
        self.line = 0
        self.clear_after = 2.5

    def add(self, words):
        """words: objects with .text, .start, .end (seconds, any clock): paced by their sung spacing."""
        if not words:
            return
        t = self.now()
        base = max(t, self.last_release)
        first = words[0].start
        span = max(0.0, words[-1].start - first)
        squeeze = min(1.0, 1.2 / span) if span > 1.2 else 1.0  # never take more than ~1.2 s to catch up
        for w in words:
            self.queue.append((base + (w.start - first) * squeeze, w.text))
        self.last_release = self.queue[-1][0] + 0.08

    def tick(self):
        t = self.now()
        out = []
        while self.queue and self.queue[0][0] <= t:
            _, text = self.queue.pop(0)
            out += self._word(text, t)
        if self.card and not self.queue and t - self.last_word_at > self.clear_after:
            self.card = None
            out.append(("clear", None))
        return out

    def show_now(self, text, line_break=False):
        """A word that's due right now (prepared tracks): no pacing queue."""
        return self._word(text, self.now(), line_break)

    def _word(self, text, t, line_break=False):
        if self.clean != "off" and is_explicit(text):
            if self.clean == "skip":
                return []
            text = mask(text)
        n = norm_word(text)
        pause = t - self.last_word_at > 0.8 or line_break
        self.last_word_at = t
        mode = self.mode
        big = mode == "word" or (mode == "auto" and len(n) >= 6 and n not in STOP)
        full = (not self.card or self.card["layout"] == "word" or len(self.card["words"]) >= self.max_words
                or (mode == "line" and len(self.card["words"]) >= 8))
        if big or full or pause:
            if pause or not self.card:
                self.line += 1
            stop_lead = mode != "word" and n in STOP and not big
            layout = "word" if big else "phrase" if stop_lead else "line" if mode == "line" else "phrase"
            self.id += 1
            self.card = {"id": self.id, "layout": layout, "chorus": False, "line": self.line,
                         "words": [{"text": text, "emph": big and len(n) >= 7}]}
            self.card["font"] = font_for(self.card, self.style, self.all_fonts)
            return [("card", self._public()), ("word", 0)]
        self.card["words"].append({"text": text, "emph": False})
        return [("card", self._public()), ("word", len(self.card["words"]) - 1)]

    def _public(self):
        c = self.card
        return {"id": c["id"], "layout": c["layout"], "chorus": c["chorus"], "font": c["font"],
                "words": [dict(w) for w in c["words"]]}
