"""Loop Maker on generated clips: it must find the real repeat, write DXV, and leave no jump
at the seam."""
import math

import numpy as np
import pytest

from rlt import media
from rlt.loopmaker import Settings, make_loop


def _orbit_clip(path, seconds, period, size=(320, 180), fps=30, drift=0.0):
    """A dot circling with the given period over a slowly shifting background."""
    w, h = size
    wr = media.Writer(path, w, h, fps, "h264")
    yy, xx = np.mgrid[0:h, 0:w]
    for i in range(int(seconds * fps)):
        t = i / fps
        cx = w / 2 + 60 * math.cos(2 * math.pi * t / period)
        cy = h / 2 + 50 * math.sin(2 * math.pi * t / period)
        img = np.zeros((h, w, 3), np.uint8)
        img[..., 2] = (40 + 30 * math.sin(2 * math.pi * t / period) + drift * t) % 255
        img[(xx - cx) ** 2 + (yy - cy) ** 2 < 18 ** 2] = (255, 200, 40)
        wr.write(img)
    wr.close()


def test_finds_the_repeat_and_writes_seamless_dxv(tmp_path):
    src = tmp_path / "orbit.mp4"
    _orbit_clip(src, 7.3, period=3.0)
    r = make_loop(src, tmp_path / "out", Settings(), log=lambda *_: None)
    assert media.codec_of(r.output) == "dxv"
    assert abs(r.plan.length - 6.0) < 0.1            # two full orbits, the longest clean loop
    assert r.seam_jump < 1.6
    frames = list(media.frames(r.output))
    assert len(frames) == r.plan.b - r.plan.a
    assert r.preview and r.preview.exists()


def test_blends_a_clip_that_never_repeats(tmp_path):
    src = tmp_path / "zoom.mp4"
    w, h = 256, 144
    wr = media.Writer(src, w, h, 30, "h264")
    for i in range(150):                              # a steady fade up: no two frames alike
        wr.write(np.full((h, w, 3), 20 + i, np.uint8))
    wr.close()
    r = make_loop(src, tmp_path / "out", Settings(preview=False), log=lambda *_: None)
    assert r.plan.n >= 2
    assert r.seam_jump < 2.5                           # spread over the blend, not one hard cut


@pytest.mark.parametrize("codec", ["hap", "prores"])
def test_other_codecs(tmp_path, codec):
    src = tmp_path / "orbit.mp4"
    _orbit_clip(src, 4.2, period=2.0, size=(322, 182))   # odd-ish size: DXT codecs pad to 4
    r = make_loop(src, tmp_path / "out", Settings(codec=codec, preview=False), log=lambda *_: None)
    assert media.codec_of(r.output) == codec


def test_morph_blend_runs(tmp_path):
    src = tmp_path / "orbit.mp4"
    _orbit_clip(src, 5.0, period=2.3, drift=6.0)
    r = make_loop(src, tmp_path / "out", Settings(blend="morph", fade=0.5, preview=False), log=lambda *_: None)
    assert r.plan.blend == "morph" and r.seam_jump < 2.0
