"""Reading and writing video through the ffmpeg that ships with imageio-ffmpeg (it includes
Resolume's DXV encoder, so no separate ffmpeg or Alley step is needed)."""
from __future__ import annotations

import logging
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import imageio_ffmpeg
import numpy as np

logging.getLogger("imageio_ffmpeg").setLevel(logging.ERROR)   # it warns whenever we read scaled

VIDEO_EXTS = {".mov", ".mp4", ".m4v", ".avi", ".mkv", ".webm", ".mxf", ".mpg", ".mpeg", ".gif"}

# codec name -> (ffmpeg encoder, pixel format fed in, pixel format out, extra output args, file extension)
CODECS = {
    "dxv": ("dxv", "rgba", "rgba", [], ".mov"),                       # DXV3 normal quality (DXT1, no alpha)
    "hap": ("hap", "rgba", "rgba", ["-format", "hap"], ".mov"),
    "prores": ("prores_ks", "rgb24", "yuv422p10le", ["-profile:v", "3"], ".mov"),
    "h264": ("libx264", "rgb24", "yuv420p", ["-crf", "16", "-preset", "medium"], ".mp4"),
}


def ffmpeg_exe() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def _has_encoder(exe: str, encoder: str) -> bool:
    try:
        out = subprocess.run([exe, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    except OSError:
        return False
    return any(line.split()[1:2] == [encoder] for line in out.splitlines() if line.strip())


def ensure_codec(codec: str) -> str:
    """Make sure the ffmpeg in use can write `codec`. If the bundled one can't, use one on the
    PATH (e.g. Homebrew's) that can. Returns the ffmpeg path."""
    import os
    import shutil
    enc = CODECS[codec][0]
    exe = ffmpeg_exe()
    if _has_encoder(exe, enc):
        return exe
    other = shutil.which("ffmpeg")
    if other and _has_encoder(other, enc):
        os.environ["IMAGEIO_FFMPEG_EXE"] = other
        return other
    raise RuntimeError(f"this ffmpeg ({exe}) can't write {codec}. Install a newer one "
                       f"(brew install ffmpeg) or choose --codec hap")


@dataclass
class Info:
    width: int
    height: int
    fps: float
    duration: float
    has_alpha: bool


def probe(path: Path) -> Info:
    gen = imageio_ffmpeg.read_frames(str(path))
    meta = next(gen)
    gen.close()
    w, h = meta["size"]
    proc = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Video:.*", proc.stderr)
    alpha = bool(m and re.search(r"\b(rgba|bgra|argb|abgr|yuva\w*|gbrap\w*|pal8)\b", m.group(0)))
    return Info(int(w), int(h), float(meta.get("fps") or 30.0), float(meta.get("duration") or 0.0), alpha)


def frames(path: Path, size: tuple[int, int] | None = None):
    """Yield every frame as an (h, w, 3) uint8 array, optionally scaled to size=(w, h)."""
    out = ["-vf", f"scale={size[0]}:{size[1]}:flags=area"] if size else None
    gen = imageio_ffmpeg.read_frames(str(path), output_params=out)
    meta = next(gen)
    w, h = size or meta["size"]
    try:
        for buf in gen:
            yield np.frombuffer(buf, np.uint8).reshape(h, w, 3)
    finally:
        gen.close()


class Writer:
    """Encode RGB frames (h, w, 3 uint8) to a file in one of CODECS."""

    def __init__(self, path: Path, width: int, height: int, fps: float, codec: str = "dxv"):
        enc, fmt_in, fmt_out, extra, _ = CODECS[codec]
        self.alpha = fmt_in == "rgba"
        # DXT-based codecs work on 4x4 blocks: pad odd sizes with black edge pixels
        pad = []
        if codec in ("dxv", "hap") and (width % 4 or height % 4):
            pad = ["-vf", "pad=ceil(iw/4)*4:ceil(ih/4)*4"]
        self.gen = imageio_ffmpeg.write_frames(
            str(path), (width, height), pix_fmt_in=fmt_in, pix_fmt_out=fmt_out, fps=fps, quality=None,
            codec=enc, macro_block_size=1, ffmpeg_log_level="error", output_params=pad + extra + ["-an"])
        self.gen.send(None)
        self._opaque = None

    def write(self, frame: np.ndarray) -> None:
        if self.alpha:
            h, w, _ = frame.shape
            if self._opaque is None or self._opaque.shape[:2] != (h, w):
                self._opaque = np.empty((h, w, 4), np.uint8)
                self._opaque[..., 3] = 255
            self._opaque[..., :3] = frame
            frame = self._opaque
        self.gen.send(np.ascontiguousarray(frame))

    def close(self) -> None:
        self.gen.close()


def codec_of(path: Path) -> str:
    """The video codec name ffmpeg reports for a file (e.g. 'dxv', 'h264')."""
    proc = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Video: (\w+)", proc.stderr)
    return m.group(1) if m else ""
