"""NDI output: a steady video stream of the Scene (BGRA with alpha), so Resolume can key nothing."""
from __future__ import annotations

import threading
import time
from fractions import Fraction

import numpy as np


class NDIOutput:
    def __init__(self, scene, name="Lyric Visualizer", fps=30):
        self.scene = scene
        self.name = name
        self.fps = fps
        self.running = False
        self.thread = None
        self.error = ""
        self.frames = 0
        self.late = 0  # frames sent more than half a frame late (the resource manager watches this)
        self.sender = None

    def start(self) -> bool:
        try:
            from cyndilib.sender import Sender
            from cyndilib.video_frame import VideoSendFrame
            from cyndilib.wrapper.ndi_structs import FourCC
        except Exception as e:  # library or NDI runtime missing
            self.error = f"NDI unavailable: {e}"
            return False
        try:
            self.sender = Sender(self.name)
            vf = VideoSendFrame()
            vf.set_resolution(self.scene.w, self.scene.h)
            vf.set_frame_rate(Fraction(self.fps, 1))
            vf.set_fourcc(FourCC.BGRA)
            self.sender.set_video_frame(vf)
            self.sender.open()
        except Exception as e:
            self.error = f"NDI failed to start: {e}"
            return False
        self.running = True
        self.thread = threading.Thread(target=self._run, name="ndi", daemon=True)
        self.thread.start()
        return True

    def _run(self):
        period = 1.0 / self.fps
        last = None
        next_t = time.monotonic()
        while self.running:
            now = time.monotonic()
            # Redraw only while something moves; otherwise resend the last frame.
            if last is None or self.scene.animating(now) or now - self.scene.changed_at < 1.0:
                last = np.ascontiguousarray(self.scene.render(now)).ravel()
            try:
                self.sender.write_video(last)
                self.frames += 1
            except Exception as e:
                self.error = f"NDI send error: {e}"
            next_t += period
            delay = next_t - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                if delay < -period * 0.5:
                    self.late += 1
                next_t = time.monotonic()

    def stop(self):
        self.running = False
        if self.thread:
            self.thread.join(timeout=1)
        if self.sender:
            try:
                self.sender.close()
            except Exception:
                pass
