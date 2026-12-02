"""Draws the lyrics for NDI with Skia. Same framing and animation as web/js/renderer.js."""
from __future__ import annotations

import threading
import time

import numpy as np
import skia

import math

from .layout import BASELINE_SHIFT, apply_case, layout_card
from .motion import card_motion

DEFAULT_STYLE = {
    "case": "upper", "reveal": "build", "anim": "pop", "color": "#ffffff", "accent": "#ffd23f",
    "bg": "transparent", "size": 0.9, "margin": 0.07, "pulse": 0.5, "glow": 0.0, "motion": "center",
}


def _ease(x):
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def card_anim(anim, a, box_h):
    if anim == "pop":
        return min(1, a / 0.08), 1 + 0.12 * max(0.0, 1 - a / 0.18) ** 2, 0.0
    if anim == "fade":
        return min(1, a / 0.25), 1.0, 0.0
    if anim == "slide":
        return min(1, a / 0.15), 1.0, 0.06 * box_h * (1 - _ease(a / 0.25))
    if anim == "zoom":
        return min(1, a / 0.15), 0.85 + 0.15 * _ease(a / 0.3), 0.0
    return 1.0, 1.0, 0.0


def word_alpha(reveal, layout, k, cur, since):
    if layout == "word" or reveal == "all":
        return 1.0
    if k <= cur:
        return min(1.0, since / 0.08) if reveal == "build" else 1.0
    return 0.3 if reveal == "karaoke" else 0.0


def parse_color(c: str, default=(255, 255, 255)):
    try:
        c = c.strip().lstrip("#")
        if len(c) == 3:
            c = "".join(ch * 2 for ch in c)
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    except Exception:
        return default


def family_of(path) -> str:
    tf = skia.Typeface.MakeFromFile(str(path))
    return tf.getFamilyName() if tf else ""


class Scene:
    """Current card + style. Thread-safe: the server updates it, the NDI thread draws it."""

    def __init__(self, width=1920, height=1080, fontbook=None, background="transparent"):
        self.w, self.h = width, height
        self.background = background  # 'follow' = use the app's background, else a fixed one
        self.fontbook = fontbook
        self.lock = threading.Lock()
        self.style = dict(DEFAULT_STYLE)
        if background != "follow":
            self.style["bg"] = background
        self.card = None
        self.word = -1
        self.word_times: dict[int, float] = {}
        self.shown_at = 0.0
        self.level = 0.0
        self.lvl = 0.0
        self._tf: dict[str, skia.Typeface] = {}
        self._layout = None
        self._layout_key = None
        self.surface = skia.Surface(skia.ImageInfo.MakeN32Premul(width, height))
        self.changed_at = time.monotonic()
        self._render_lock = threading.Lock()  # NDI thread and the preview endpoint share one surface
        self.backdrop = None  # sandbox: generated image under the words, cross-faded
        self.prev_backdrop = None
        self.backdrop_at = 0.0
        self.fade = 1.5
        self.melter = None  # live mode: AI keyframes melted at the output frame rate (lyricviz.melt.Melter)
        self.live = False

    def set_backdrop(self, data: bytes | None):
        img = skia.Image.MakeFromEncoded(skia.Data.MakeWithCopy(data)) if data else None
        with self.lock:
            self.prev_backdrop = self.backdrop
            self.backdrop = img
            self.backdrop_at = time.monotonic()
            self.changed_at = self.backdrop_at

    def _draw_cover(self, c, img, alpha):
        if img is None or alpha <= 0:
            return
        s = max(self.w / img.width(), self.h / img.height())
        w, h = img.width() * s, img.height() * s
        p = skia.Paint(AntiAlias=True, Alphaf=min(1.0, alpha))
        c.drawImageRect(img, skia.Rect.MakeXYWH((self.w - w) / 2, (self.h - h) / 2, w, h), skia.SamplingOptions(skia.FilterMode.kLinear), p)

    # ---- updates (from the hub)
    def set_style(self, s: dict):
        with self.lock:
            for k, v in s.items():
                if k in DEFAULT_STYLE and not (k == "bg" and self.background != "follow"):
                    self.style[k] = v
            self._layout_key = None
            self.changed_at = time.monotonic()

    def show_card(self, card):
        with self.lock:
            self.card = card
            self.word = -1
            self.word_times = {}
            self.shown_at = time.monotonic()
            self._layout_key = None
            self.changed_at = self.shown_at

    def set_word(self, i: int):
        with self.lock:
            now = time.monotonic()
            for k in range(self.word + 1, i + 1):
                self.word_times[k] = now
            self.word = i
            self.changed_at = now

    def set_level(self, v: float):
        self.level = float(v)

    def forget_font(self, name: str):
        self._tf.pop(name, None)

    # ---- drawing
    def typeface(self, name: str) -> skia.Typeface:
        tf = self._tf.get(name)
        if tf is None:
            p = self.fontbook.path(name) if self.fontbook else None
            tf = skia.Typeface.MakeFromFile(str(p)) if p else None
            if tf is None:
                p = self.fontbook.path("Anton") if self.fontbook else None
                tf = skia.Typeface.MakeFromFile(str(p)) if p else skia.Typeface.MakeDefault()
            self._tf[name] = tf
        return tf

    def animating(self, now: float) -> bool:
        """True while something on screen is still moving (entrance, word fade-in, pulse, backdrop cross-fade)."""
        if self.live and self.melter is not None and self.melter.ready:
            return True
        if self.backdrop is not None and now - self.backdrop_at < self.fade + 0.1:
            return True
        if self.card and now - self.changed_at < 0.5:
            return True
        return self.card is not None and float(self.style.get("pulse", 0)) > 0 and (self.level > 0.01 or self.lvl > 0.01)

    def render(self, now: float | None = None) -> np.ndarray:
        """Returns an (h, w, 4) uint8 BGRA array, straight (not premultiplied) alpha."""
        with self._render_lock:
            return self._render(now)

    def _render(self, now):
        now = time.monotonic() if now is None else now
        with self.lock:
            st = dict(self.style)
            card = self.card
            cur = self.word
            wt = dict(self.word_times)
            shown = self.shown_at
            bd, prev, bd_at = self.backdrop, self.prev_backdrop, self.backdrop_at
            melter = self.melter if self.live else None
        c = self.surface.getCanvas()
        bg = st.get("bg", "transparent")
        if bg == "black":
            c.clear(skia.ColorBLACK)
        elif bg == "green":
            c.clear(skia.Color(0, 177, 64))
        elif bg not in ("transparent", "") and isinstance(bg, str) and bg.startswith("#"):
            c.clear(skia.Color(*parse_color(bg, (0, 0, 0))))
        else:
            c.clear(skia.ColorTRANSPARENT)
        live = melter.frame(now) if melter is not None and melter.ready else None
        if live is not None:
            self._draw_cover(c, skia.Image.fromarray(live, colorType=skia.kBGRA_8888_ColorType, alphaType=skia.kOpaque_AlphaType), 1.0)
        elif bd is not None or prev is not None:
            k = min(1.0, (now - bd_at) / self.fade)
            if k < 1:
                self._draw_cover(c, prev, 1.0)
            self._draw_cover(c, bd, k if prev is not None else k)
        self.lvl += (self.level - self.lvl) * 0.35
        if card and card.get("words"):
            margin = float(st.get("margin", 0.07))
            bw, bh = self.w * (1 - 2 * margin), self.h * (1 - 2 * margin)
            font_name = card.get("font") or "Anton"
            key = (card.get("id"), font_name, st.get("case"), float(st.get("size", 0.9)), margin)
            tf = self.typeface(font_name)
            if key != self._layout_key:
                f100 = skia.Font(tf, 100)
                texts = [apply_case(w["text"], st.get("case", "upper")) for w in card["words"]]
                self._layout = layout_card(texts, card.get("layout", "phrase"), lambda t: f100.measureText(t) / 100,
                                           bw, bh, scale=float(st.get("size", 0.9)))
                self._layout_key = key
            L = self._layout
            alpha, scale, dy = card_anim(st.get("anim", "pop"), now - shown, bh)
            scale *= 1 + float(st.get("pulse", 0)) * self.lvl * 0.1
            font = skia.Font(tf, L["size"])
            font.setEdging(skia.Font.Edging.kAntiAlias)
            font.setSubpixel(True)
            col = parse_color(st.get("color", "#ffffff"))
            acc = parse_color(st.get("accent", "#ffd23f"))
            glow = float(st.get("glow", 0))
            ms, mdx, mdy, mrot = card_motion(card.get("id"), card.get("layout", "phrase"), st.get("motion", "center"))
            scale *= ms
            c.save()
            c.translate(self.w / 2 + mdx * bw, self.h / 2 + mdy * bh + dy)
            if mrot:
                c.rotate(math.degrees(mrot))
            c.scale(scale, scale)
            for line in L["lines"]:
                for w in line["words"]:
                    k = w["i"]
                    a = alpha * word_alpha(st.get("reveal", "build"), card.get("layout"), k, cur, now - wt.get(k, now))
                    if a <= 0.001:
                        continue
                    rgb = acc if card["words"][k].get("emph") else col
                    y = line["y"] + BASELINE_SHIFT * L["size"]
                    if glow > 0:
                        gp = skia.Paint(AntiAlias=True, Color=skia.Color(*rgb, int(255 * a * 0.9)),
                                        MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, L["size"] * 0.12 * glow))
                        c.drawString(w["text"], w["x"], y, font, gp)
                    p = skia.Paint(AntiAlias=True, Color=skia.Color(*rgb, int(round(255 * a))))
                    c.drawString(w["text"], w["x"], y, font, p)
            c.restore()
        img = self.surface.makeImageSnapshot()
        return img.toarray(colorType=skia.kBGRA_8888_ColorType, alphaType=skia.kUnpremul_AlphaType)
