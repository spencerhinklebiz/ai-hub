"""Melt between generated images so 1-5 new images a second play as smooth 30 fps video.

Each new keyframe is morphed from the previous one along the optical flow between them (OpenCV DIS
flow, fast on a laptop CPU), so shapes slide and flow into each other instead of cutting. A slow
liquid wobble on top makes the in-betweens look deliberate ("melting") rather than interpolated.
The morph is timed to finish as the next keyframe is due, so motion never stops.

Runs on the CPU at a modest working size (default 960x540); the NDI renderer scales it up.
Without OpenCV it falls back to a plain cross-fade.
"""
from __future__ import annotations

import threading
import time

import numpy as np

try:
    import cv2
except ImportError:  # optional: pip install opencv-python-headless
    cv2 = None


class Melter:
    def __init__(self, width=960, height=540, mode="flow", wobble=0.35, flow_scale=0.5):
        self.w, self.h = int(width), int(height)
        self.mode = mode if cv2 is not None else "dissolve"
        self.wobble = float(wobble)  # 0 = clean morph, 1 = very liquid
        self.flow_scale = float(flow_scale)  # flow is computed at this fraction of the working size
        self.lock = threading.Lock()
        self.prev = None  # float32 HxWx3, 0..255 (BGR)
        self.cur = None
        self.fwd = None  # flow prev -> cur (HxWx2, pixels)
        self.bwd = None
        self.start = 0.0
        self.dur = 0.5
        self.last_push = 0.0
        self.interval = 0.5  # running estimate of time between keyframes
        self.count = 0
        yy, xx = np.mgrid[0:self.h, 0:self.w].astype(np.float32)
        self.gx, self.gy = xx, yy
        self._dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST) if cv2 is not None else None
        self.stats = {"flow_ms": 0.0, "frame_ms": 0.0}
        self._cache = (None, None)  # (time, frame): NDI and browser viewers asking for the same moment share one

    # ------------------------------------------------------------------ input
    def decode(self, data) -> np.ndarray | None:
        """bytes (JPEG/PNG) or an HxWx3/4 uint8 array (BGR/BGRA) -> working-size float32 BGR."""
        if data is None:
            return None
        if isinstance(data, (bytes, bytearray, memoryview)):
            if cv2 is None:
                return None
            img = cv2.imdecode(np.frombuffer(bytes(data), np.uint8), cv2.IMREAD_COLOR)
        else:
            img = np.asarray(data)
            if img.ndim == 3 and img.shape[2] == 4:
                img = img[..., :3]
        if img is None or img.ndim != 3:
            return None
        if img.shape[1] != self.w or img.shape[0] != self.h:
            img = self._cover(img)
        return img.astype(np.float32)

    def _cover(self, img):
        h, w = img.shape[:2]
        s = max(self.w / w, self.h / h)
        nw, nh = max(self.w, round(w * s)), max(self.h, round(h * s))
        if cv2 is not None:
            img = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
        else:
            ys = (np.arange(nh) / s).astype(int).clip(0, h - 1)
            xs = (np.arange(nw) / s).astype(int).clip(0, w - 1)
            img = img[ys][:, xs]
        x0, y0 = (nw - self.w) // 2, (nh - self.h) // 2
        return img[y0:y0 + self.h, x0:x0 + self.w]

    def push(self, data, now: float | None = None) -> bool:
        """A new keyframe. Returns False if it couldn't be decoded."""
        now = time.monotonic() if now is None else now
        img = self.decode(data)
        if img is None:
            return False
        fwd = bwd = None
        with self.lock:
            # where the picture is right now becomes the start of the next morph, so nothing jumps
            base = self._frame_locked(now) if self.cur is not None else None
        if base is not None and self.mode == "flow":
            t0 = time.monotonic()
            fwd, bwd = self._flows(base, img)
            self.stats["flow_ms"] = (time.monotonic() - t0) * 1000
        with self.lock:
            if self.last_push:
                gap = now - self.last_push
                self.interval = min(3.0, max(0.12, 0.7 * self.interval + 0.3 * gap))
            self.last_push = now
            self.prev = base if base is not None else img
            self.cur = img
            self.fwd, self.bwd = fwd, bwd
            self.start = now
            self.dur = self.interval * 1.05  # just a touch longer than the gap: always moving, never waiting
            self.count += 1
        return True

    def _flows(self, a, b):
        s = self.flow_scale
        size = (max(16, int(self.w * s)), max(16, int(self.h * s)))
        ga = cv2.cvtColor(cv2.resize(a.astype(np.uint8), size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        gb = cv2.cvtColor(cv2.resize(b.astype(np.uint8), size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        f = self._dis.calc(ga, gb, None)
        r = self._dis.calc(gb, ga, None)
        up = lambda fl: cv2.resize(fl, (self.w, self.h), interpolation=cv2.INTER_LINEAR) / s
        return up(f), up(r)

    # ------------------------------------------------------------------ output
    @property
    def ready(self) -> bool:
        return self.cur is not None

    def frame(self, now: float | None = None) -> np.ndarray | None:
        """The picture at this moment, HxWx4 uint8 BGRA (opaque)."""
        now = time.monotonic() if now is None else now
        ct, cf = self._cache
        if cf is not None and ct is not None and abs(now - ct) < 0.012 and ct >= self.start:
            return cf
        t0 = time.monotonic()
        with self.lock:
            out = self._frame_locked(now)
        if out is None:
            return None
        bgra = np.empty((self.h, self.w, 4), np.uint8)
        np.clip(out, 0, 255, out=out)
        bgra[..., :3] = out
        bgra[..., 3] = 255
        self.stats["frame_ms"] = (time.monotonic() - t0) * 1000
        self._cache = (now, bgra)
        return bgra

    def _frame_locked(self, now):
        if self.cur is None:
            return None
        t = min(1.0, max(0.0, (now - self.start) / max(1e-3, self.dur)))
        t = t * t * (3 - 2 * t)  # ease in and out
        if t >= 1.0 or self.prev is None:
            return self._wobble(self.cur, now, 0.0)
        if self.mode == "flow" and self.fwd is not None and cv2 is not None:
            # pull prev forward along its flow by t, and cur back along its flow by (1 - t), then blend
            a = cv2.remap(self.prev, self.gx - self.bwd[..., 0] * t, self.gy - self.bwd[..., 1] * t, cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_REFLECT)
            b = cv2.remap(self.cur, self.gx - self.fwd[..., 0] * (1 - t), self.gy - self.fwd[..., 1] * (1 - t), cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_REFLECT)
            mixed = a * (1 - t) + b * t
        else:
            mixed = self.prev * (1 - t) + self.cur * t
        return self._wobble(mixed, now, 4 * t * (1 - t))

    def _wobble(self, img, now, mid):
        """A slow liquid drift, strongest mid-morph; a whisper at rest so the image keeps breathing."""
        amt = self.wobble * (0.25 + 0.75 * mid) * min(self.w, self.h) * 0.012
        if amt < 0.05 or cv2 is None:
            return img.copy()
        ph = now * 0.6
        ys = np.arange(self.h, dtype=np.float32)[:, None]
        xs = np.arange(self.w, dtype=np.float32)[None, :]
        # each term varies along one axis only, so build rows/columns and let broadcasting do the rest
        dx = np.sin(ys * (6.0 / self.h) * np.pi + ph) * amt + np.sin(xs * (3.0 / self.w) * np.pi - ph * 0.7) * (amt * 0.5)
        dy = np.cos(xs * (5.0 / self.w) * np.pi + ph * 0.8) * amt + np.cos(ys * (2.0 / self.h) * np.pi + ph * 0.5) * (amt * 0.5)
        return cv2.remap(img, self.gx + dx, self.gy + dy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
