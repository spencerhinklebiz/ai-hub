"""Loop Maker: turn a clip that doesn't loop into one that does, so Resolume can play it on
plain Loop (no Bounce, nothing playing backwards).

How it works
1. Find the loop point. The clip is scanned at low resolution for a pair of frames a < b where
   frame b looks like frame a AND the picture is moving the same way at both (so the motion
   carries through the seam). Longer loops are preferred when the match is about as good.
2. Blend the seam. The output plays frames a..b-1. Its last N frames are blended into the N
   frames just before a, so the end of the file flows into its start. The blend window is
   centred on the match when the clip has room.
3. Blend style. 'dissolve' cross-fades. 'morph' warps both pictures along the motion between
   them (optical flow) so moving shapes slide into place instead of ghosting. 'auto' measures
   whether the motion between the two seam frames is trackable and picks morph only then.
4. Encode to DXV (default), HAP, ProRes or H.264, and write a short seam preview.

The output is (b - a) frames long, which is shorter than the source.
"""
from __future__ import annotations

import math
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import media

AN_W, AN_H = 64, 36          # analysis resolution
MAX_COARSE = 900             # frames compared in the coarse search


@dataclass
class Settings:
    codec: str = "dxv"
    blend: str = "auto"          # auto | dissolve | morph
    fade: float | None = None    # blend length in seconds; None = choose from how good the match is
    max_fade: float = 2.0
    min_length: float | None = None   # shortest loop allowed, seconds; None = half the clip (at least 2 s)
    preview: bool = True


@dataclass
class Plan:
    a: int               # first output frame (source index)
    b: int               # one past the last output frame
    n: int               # blend length in frames
    fps: float
    total: int           # frames in the source
    cost: float          # seam mismatch, in units of a normal frame-to-frame step
    blend: str
    notes: list[str] = field(default_factory=list)

    @property
    def length(self) -> float:
        return (self.b - self.a) / self.fps


@dataclass
class Result:
    output: Path
    preview: Path | None
    plan: Plan
    seam_jump: float     # step across the seam in the output, as a multiple of its median frame step


# --------------------------------------------------------------------- analysis
def _analysis_frames(path: Path) -> np.ndarray:
    return np.stack([f.astype(np.float32) / 255.0 for f in media.frames(path, (AN_W, AN_H))])


def _pair_cost(F: np.ndarray, V: np.ndarray, A: np.ndarray, B: np.ndarray) -> np.ndarray:
    """RMS mismatch between frames A[i] and B[j], plus their motion (velocity) mismatch."""
    def rms_matrix(X, Y):
        x2 = (X * X).sum(1)[:, None]
        y2 = (Y * Y).sum(1)[None, :]
        d = np.maximum(x2 + y2 - 2.0 * X @ Y.T, 0.0)
        return np.sqrt(d / X.shape[1])
    Fa, Fb = F[A].reshape(len(A), -1), F[B].reshape(len(B), -1)
    Va, Vb = V[A].reshape(len(A), -1), V[B].reshape(len(B), -1)
    return rms_matrix(Fa, Fb) + 0.75 * rms_matrix(Va, Vb)


def find_loop(F: np.ndarray, fps: float, s: Settings) -> Plan:
    T = len(F)
    if T < 8:
        raise ValueError("clip is too short to loop")
    V = np.zeros_like(F)
    V[:-1] = F[1:] - F[:-1]
    steps = np.sqrt(((F[1:] - F[:-1]) ** 2).reshape(T - 1, -1).mean(1))
    step = float(np.median(steps)) or 1e-4             # a normal frame-to-frame change

    min_len = s.min_length if s.min_length is not None else max(2.0, 0.5 * T / fps)
    min_len_f = min(int(round(min_len * fps)), T - 2)
    n_min = min(int(round(0.25 * fps)), T // 8)        # need room for at least a short blend

    # coarse search on a subsampled grid, then refine around the best pair at full rate
    stride = max(1, math.ceil(T / MAX_COARSE))
    idx = np.arange(0, T - 1, stride)

    def search(A, B):
        C = _pair_cost(F, V, A, B) / step
        L = B[None, :] - A[:, None]
        ok = (L >= min_len_f) & ((A[:, None] + (T - 1 - B[None, :])) >= n_min)
        # prefer longer loops: a loop half as long must match ~15% better to win
        C = np.where(ok, C * (1.0 + 0.3 * (1.0 - L / T)), np.inf)
        i, j = np.unravel_index(np.argmin(C), C.shape)
        return int(A[i]), int(B[j]), float(C[i, j])

    a, b, _ = search(idx, idx)
    if stride > 1:
        A = np.arange(max(0, a - stride), min(T - 1, a + stride + 1))
        B = np.arange(max(0, b - stride), min(T - 1, b + stride + 1))
        a, b, _ = search(A, B)
    if not math.isfinite(_):
        raise ValueError("no loop found that meets the minimum length; lower --min-length")
    cost = float(_pair_cost(F, V, np.array([a]), np.array([b]))[0, 0] / step)

    # blend length: a near-perfect match needs only a short blend, a poor one a longer one
    if s.fade is not None:
        n = int(round(s.fade * fps))
    else:
        n = int(round(min(s.max_fade, 0.4 + 0.12 * max(cost - 1.0, 0.0)) * fps))
    n = max(2, min(n, (b - a) // 2))
    notes = []
    room = a + (T - b)                                 # frames available before a and after b
    if n > room:
        notes.append(f"blend shortened to {room / fps:.2f}s (no more footage around the loop point)")
        n = max(room, 1)
    # centre the blend on the match: shift both ends by up to n/2 into the frames after b
    shift = min(max(n // 2, n - a), T - b)
    a, b = a + shift, b + shift
    return Plan(a=a, b=b, n=n, fps=fps, total=T, cost=cost, blend=s.blend, notes=notes)


# --------------------------------------------------------------------- blending
def _smooth(x: float) -> float:
    return x * x * (3 - 2 * x)


def _flow(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Dense optical flow x -> y, computed at up to 640 px wide and scaled to full size."""
    import cv2
    h, w = x.shape[:2]
    k = min(1.0, 640.0 / w)
    sw, sh = max(8, int(w * k)), max(8, int(h * k))
    gx = cv2.cvtColor(cv2.resize(x, (sw, sh), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
    gy = cv2.cvtColor(cv2.resize(y, (sw, sh), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
    f = cv2.calcOpticalFlowFarneback(gx, gy, None, 0.5, 4, 21, 3, 7, 1.5, 0)
    if k < 1.0:
        f = cv2.resize(f, (w, h), interpolation=cv2.INTER_LINEAR) / k
    return f


def _warp(img: np.ndarray, flow: np.ndarray, t: float) -> np.ndarray:
    import cv2
    h, w = img.shape[:2]
    gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    return cv2.remap(img, gx - t * flow[..., 0], gy - t * flow[..., 1], cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_REFLECT)


def morph_is_trackable(x: np.ndarray, y: np.ndarray) -> bool:
    """True when warping x along the flow explains y much better than a plain dissolve would."""
    f = _flow(x, y)
    plain = np.abs(x.astype(np.float32) - y).mean()
    warped = np.abs(_warp(x, f, 1.0).astype(np.float32) - y).mean()
    return plain > 1.0 and warped < 0.6 * plain


def blend(x: np.ndarray, y: np.ndarray, w: float, style: str) -> np.ndarray:
    """Mix from x (w=0) to y (w=1)."""
    if style == "morph":
        f = _flow(x, y)
        xw = _warp(x, f, w).astype(np.float32)
        yw = _warp(y, -f, 1.0 - w).astype(np.float32)
        return np.clip((1 - w) * xw + w * yw + 0.5, 0, 255).astype(np.uint8)
    return np.clip((1 - w) * x.astype(np.float32) + w * y.astype(np.float32) + 0.5, 0, 255).astype(np.uint8)


# --------------------------------------------------------------------- render
def output_path(src: Path, out_dir: Path, codec: str) -> Path:
    return out_dir / f"{src.stem} (loop){media.CODECS[codec][4]}"


def make_loop(src: Path, out_dir: Path, s: Settings | None = None, log=print) -> Result:
    s = s or Settings()
    src, out_dir = Path(src), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    info = media.probe(src)
    if info.has_alpha and s.codec == "dxv":
        log("  note: the source has transparency; DXV normal quality has none (use --codec hap for HAP Alpha later)")
    log(f"  reading {src.name} ({info.width}x{info.height}, {info.fps:.3g} fps)")
    F = _analysis_frames(src)
    plan = find_loop(F, info.fps, s)
    log(f"  loop: frames {plan.a}-{plan.b - 1} of {plan.total} ({plan.length:.2f}s of {plan.total / info.fps:.2f}s), "
        f"match {plan.cost:.2f}x a normal frame step, blend {plan.n / plan.fps:.2f}s")
    for n in plan.notes:
        log("  note: " + n)

    a, b, n = plan.a, plan.b, plan.n
    early_from = a - n                 # frames [a-n, a) are blended into the last n output frames
    tail_from = b - n
    out = output_path(src, out_dir, s.codec)
    tmp = tempfile.TemporaryDirectory(prefix="loopmaker-")
    early = np.lib.format.open_memmap(Path(tmp.name) / "early.npy", mode="w+", dtype=np.uint8,
                                      shape=(n, info.height, info.width, 3))
    writer = media.Writer(out, info.width, info.height, info.fps, s.codec)
    pv_n = int(round(min(3.0, plan.length / 2) * info.fps))
    pv_head, pv_tail = [], []
    small = None
    if s.preview:
        import cv2
        k = min(1.0, 640.0 / info.width)
        pw, ph = int(info.width * k) // 2 * 2, int(info.height * k) // 2 * 2
        small = lambda fr: cv2.resize(fr, (pw, ph), interpolation=cv2.INTER_AREA)  # noqa: E731
    style = s.blend
    written, out_first, out_last, out_prev, steps = 0, None, None, None, []
    try:
        for i, fr in enumerate(media.frames(src)):
            if i >= b:
                break
            if early_from <= i < a:
                early[i - early_from] = fr
            if i < a:
                continue
            if i >= tail_from:
                j = i - tail_from
                if style == "auto":
                    style = "morph" if morph_is_trackable(fr, early[0]) else "dissolve"
                    log(f"  blend style: {style}")
                fr = blend(fr, early[j], _smooth((j + 1) / (n + 1)), style)
            writer.write(fr)
            if out_prev is not None:
                steps.append(float(np.abs(fr.astype(np.int16) - out_prev).mean()))
            if written == 0:
                out_first = fr.copy()
            out_prev = fr.astype(np.int16)
            out_last = fr
            written += 1
            if small is not None:
                if len(pv_head) < pv_n:
                    pv_head.append(small(fr))
                pv_tail.append(small(fr))
                if len(pv_tail) > pv_n:
                    pv_tail.pop(0)
    finally:
        writer.close()
        del early
        tmp.cleanup()
    if written != b - a:
        raise RuntimeError(f"decoded {written} frames, expected {b - a}")
    jump = float(np.abs(out_first.astype(np.int16) - out_last.astype(np.int16)).mean())
    med = float(np.median(steps)) if steps else 1.0
    seam_jump = jump / max(med, 1e-3)
    plan.blend = style
    preview = None
    if small is not None:
        preview = out_dir / "seam previews" / f"{src.stem} (seam).mp4"
        preview.parent.mkdir(exist_ok=True)
        ph, pw = pv_tail[0].shape[:2]
        pw_ = media.Writer(preview, pw, ph, info.fps, "h264")
        for fr in pv_tail + pv_head:
            pw_.write(fr)
        pw_.close()
    log(f"  wrote {out.name}: {plan.length:.2f}s, seam step {seam_jump:.2f}x a normal frame step")
    return Result(out, preview, plan, seam_jump)
