"""Live mode: AI keyframes from a reference picture, 1-5 a second, melted into smooth 30 fps video.

    reference (camera / video file / image / a phone's camera / the previous output)
        -> image-to-image backend (cloud, e.g. fal; or a local A1111/Forge server) with the room's prompt
        -> Melter (morphs between keyframes on the CPU)
        -> Scene backdrop -> NDI, and /api/imagine/live.mjpg for browsers and phones

Nothing here needs a graphics card on this machine. The keyframe rate is whatever the backend can
sustain (up to `fps`); a couple of requests are kept in flight so network latency doesn't halve it,
and a result that arrives after a newer one is dropped so the picture never steps backwards.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import threading
import time

import numpy as np

from .imagery import NEGATIVE
from .melt import Melter, cv2

log = logging.getLogger("lyricviz")


def encode_jpeg(img: np.ndarray, quality=85) -> bytes:
    if cv2 is None:
        raise RuntimeError("OpenCV is needed for live mode: pip install opencv-python-headless")
    ok, buf = cv2.imencode(".jpg", np.ascontiguousarray(img[..., :3]), [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("couldn't encode a JPEG")
    return buf.tobytes()


def fit(img: np.ndarray, w: int, h: int) -> np.ndarray:
    """Cover-fit resize and centre crop to w x h."""
    ih, iw = img.shape[:2]
    s = max(w / iw, h / ih)
    nw, nh = max(w, round(iw * s)), max(h, round(ih * s))
    img = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
    x0, y0 = (nw - w) // 2, (nh - h) // 2
    return img[y0:y0 + h, x0:x0 + w]


# --------------------------------------------------------------------------- reference sources
class Reference:
    """Where the structure of each keyframe comes from.

    spec: "feedback" (the last output: a slowly evolving dream), "camera:0" (a webcam), a path to an image
    or video file (videos loop), or "push" (frames posted by a phone: POST /api/imagine/reference).
    Any source can also take pushed frames; the newest pushed frame wins for a few seconds.
    """

    def __init__(self, spec: str = "feedback"):
        self.spec = spec or "feedback"
        self.lock = threading.Lock()
        self._cap = None
        self._still = None
        self._pushed = None
        self._pushed_at = 0.0
        self.error = ""
        self._open()

    @property
    def kind(self) -> str:
        if self.spec in ("feedback", "push"):
            return self.spec
        if self.spec.startswith("camera"):
            return "camera"
        return "file"

    def _open(self):
        if cv2 is None:
            return
        k = self.kind
        try:
            if k == "camera":
                idx = int(self.spec.split(":", 1)[1]) if ":" in self.spec else 0
                self._cap = cv2.VideoCapture(idx)
                if not self._cap.isOpened():
                    self.error = f"camera {idx} didn't open"
                    self._cap = None
            elif k == "file":
                img = cv2.imread(self.spec, cv2.IMREAD_COLOR)
                if img is not None:
                    self._still = img
                else:
                    self._cap = cv2.VideoCapture(self.spec)
                    if not self._cap.isOpened():
                        self.error = f"couldn't open {self.spec}"
                        self._cap = None
        except Exception as e:  # a bad source shouldn't stop the show
            self.error = str(e)
            self._cap = None

    def push(self, data: bytes) -> bool:
        """A frame from a phone camera (JPEG/PNG bytes)."""
        if cv2 is None:
            return False
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return False
        with self.lock:
            self._pushed, self._pushed_at = img, time.monotonic()
        return True

    def frame(self, feedback: np.ndarray | None = None) -> np.ndarray | None:
        """The current reference picture (BGR uint8), or None to let the backend start from nothing."""
        with self.lock:
            if self._pushed is not None and (self.kind == "push" or time.monotonic() - self._pushed_at < 3.0):
                return self._pushed
        if self._still is not None:
            return self._still
        if self._cap is not None:
            ok, img = self._cap.read()
            if not ok and self.kind == "file":  # loop the video
                self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, img = self._cap.read()
            if ok:
                return img
        if feedback is not None:
            return feedback[..., :3]
        return None

    def close(self):
        if self._cap is not None:
            self._cap.release()
            self._cap = None


# --------------------------------------------------------------------------- image-to-image backends
class FilterBackend:
    """NOT AI. A quick OpenCV paint filter tinted by the prompt's palette, for testing the pipeline offline."""
    name = "test-filter"
    ai = False

    async def img2img(self, image: bytes, prompt: str, strength: float, seed: int, palette=(), walk: float = 0.0) -> bytes:
        return await asyncio.to_thread(self._run, image, strength, seed, palette)

    def _run(self, image, strength, seed, palette):
        img = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_COLOR)
        out = cv2.stylization(img, sigma_s=40 + 40 * strength, sigma_r=0.45)
        rng = np.random.default_rng(seed)
        tint = np.array([int(palette[0][5:7], 16), int(palette[0][3:5], 16), int(palette[0][1:3], 16)], np.float32) \
            if palette and str(palette[0]).startswith("#") and len(palette[0]) == 7 else rng.uniform(60, 255, 3).astype(np.float32)
        out = out.astype(np.float32) * (1 - 0.35 * strength) + tint * (0.35 * strength)
        return encode_jpeg(np.clip(out, 0, 255).astype(np.uint8))


class FalBackend:
    """fal.ai image-to-image over HTTPS (cloud GPUs, pay per image). Needs FAL_KEY in the environment.

    Default model is fal's fast LCM image-to-image, which answers in well under a second. Any fal
    image-to-image model that takes prompt + image_url + strength works: pass --fal-model.
    """
    name = "fal"
    ai = True

    def __init__(self, model="fal-ai/fast-lcm-diffusion/image-to-image", steps=4, guidance=1.5, key=None,
                 base="https://fal.run", session=None):
        self.model = model.strip("/")
        self.steps, self.guidance = steps, guidance
        self.key = key if key is not None else os.environ.get("FAL_KEY", "")
        self.base = base.rstrip("/")
        self._session = session

    async def _sess(self):
        import aiohttp
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
        return self._session

    def body(self, image: bytes, prompt: str, strength: float, seed: int) -> dict:
        return {
            "prompt": prompt, "negative_prompt": NEGATIVE,
            "image_url": "data:image/jpeg;base64," + base64.b64encode(image).decode(),
            "strength": round(float(strength), 3), "num_inference_steps": int(self.steps),
            "guidance_scale": float(self.guidance), "seed": int(seed) & 0x7FFFFFFF,
            "num_images": 1, "sync_mode": True, "enable_safety_checker": True,
        }

    async def img2img(self, image: bytes, prompt: str, strength: float, seed: int, palette=(), walk: float = 0.0) -> bytes:
        if not self.key:
            raise RuntimeError("no fal key: set FAL_KEY (get one at fal.ai > Dashboard > Keys)")
        s = await self._sess()
        headers = {"Authorization": f"Key {self.key}", "Content-Type": "application/json"}
        seed = seed + int(walk * 3)  # no noise blending in the cloud: a new seed a few times per evolve step
        async with s.post(f"{self.base}/{self.model}", json=self.body(image, prompt, strength, seed), headers=headers) as r:
            if r.status != 200:
                raise RuntimeError(f"fal answered {r.status}: {(await r.text())[:200]}")
            data = await r.json()
        imgs = data.get("images") or ([data["image"]] if data.get("image") else [])
        if not imgs:
            raise RuntimeError("fal returned no image")
        url = imgs[0]["url"] if isinstance(imgs[0], dict) else imgs[0]
        if url.startswith("data:"):
            return base64.b64decode(url.split(",", 1)[1])
        async with s.get(url) as r:
            if r.status != 200:
                raise RuntimeError(f"couldn't download the image ({r.status})")
            return await r.read()

    async def close(self):
        if self._session is not None:
            await self._session.close()


class A1111Img2Img:
    """A local or LAN AUTOMATIC1111 / Forge server (--api): for when there's a GPU machine on the network."""
    name = "a1111"
    ai = True

    def __init__(self, url="http://127.0.0.1:7860", steps=4, cfg=1.5, sampler="Euler a", width=768, height=432):
        self.url, self.steps, self.cfg, self.sampler, self.w, self.h = url.rstrip("/"), steps, cfg, sampler, width, height

    async def img2img(self, image: bytes, prompt: str, strength: float, seed: int, palette=(), walk: float = 0.0) -> bytes:
        import aiohttp
        body = {"init_images": [base64.b64encode(image).decode()], "prompt": prompt, "negative_prompt": NEGATIVE,
                "denoising_strength": float(strength), "steps": self.steps, "cfg_scale": self.cfg,
                "seed": (int(seed) + int(walk * 3)) & 0x7FFFFFFF,
                "sampler_name": self.sampler, "width": self.w, "height": self.h}
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
            async with s.post(f"{self.url}/sdapi/v1/img2img", json=body) as r:
                if r.status != 200:
                    raise RuntimeError(f"image server answered {r.status}: {(await r.text())[:200]}")
                data = await r.json()
        return base64.b64decode(data["images"][0].split(",", 1)[-1])


# --------------------------------------------------------------------------- the live loop
# evolve: how fast the picture keeps changing on its own, in "new pictures" per second (0 = hold still
# while nothing changes; 0.25 = a fresh composition about every four seconds, drifting the whole time)
LIVE_DEFAULT = {"live": False, "fps": 3.0, "strength": 0.55, "inflight": 2, "wobble": 0.12, "melt": "flow", "evolve": 0.25}


class LiveStream:
    """Keeps keyframes coming while live is on. prompt_fn() -> (prompt, palette hexes, seed)."""

    def __init__(self, backend, reference: Reference, melter: Melter, prompt_fn, on_status=None, size=(768, 432)):
        self.backend = backend
        self.ref = reference
        self.melter = melter
        self.prompt_fn = prompt_fn
        self.on_status = on_status or (lambda s: None)
        self.size = size
        self.settings = dict(LIVE_DEFAULT)
        self.settings["strength"] = getattr(backend, "default_strength", LIVE_DEFAULT["strength"])
        self._task = None
        self._seq = 0  # requests sent
        self._shown = 0  # newest request whose result is on screen
        self._sem = None
        self.stats = {"sent": 0, "shown": 0, "dropped": 0, "failed": 0, "ms": 0, "fps": 0.0}
        self._shown_times: list[float] = []
        self.error = ""
        self._seed_frame = None
        self._walk = 0.0  # position along the noise walk (see LocalSD.noise)
        self._walk_t = 0.0  # first-frame canvas when there's no reference and nothing on screen yet

    def configure(self, s: dict):
        for k, v in (s or {}).items():
            if k in LIVE_DEFAULT:
                d = LIVE_DEFAULT[k]
                self.settings[k] = bool(v) if isinstance(d, bool) else type(d)(v)
        st = self.settings
        st["fps"] = min(5.0, max(0.5, st["fps"]))
        st["strength"] = min(1.0, max(0.0, st["strength"]))
        st["evolve"] = min(2.0, max(0.0, st["evolve"]))
        st["inflight"] = int(min(getattr(self.backend, "max_inflight", 4), max(1, st["inflight"])))
        self.melter.wobble = min(1.0, max(0.0, st["wobble"]))
        if st["melt"] in ("flow", "dissolve"):
            self.melter.mode = st["melt"] if cv2 is not None else "dissolve"
        if st["live"]:
            self.start()
        else:
            self.stop()

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self):
        if not self.running:
            if hasattr(self.backend, "warm"):  # load/download a local model in the background
                self._status(f"live: loading {self.backend.name}…")
                t = asyncio.get_running_loop().create_task(self.backend.warm())
                t.add_done_callback(lambda f: f.cancelled() or not f.exception() or self._status(f"live: {f.exception()}"))
            self._sem = asyncio.Semaphore(self.settings["inflight"])
            self._task = asyncio.get_running_loop().create_task(self._run())

    def stop(self):
        if self._task is not None:
            self._task.cancel()
            self._task = None

    def reference_jpeg(self) -> bytes | None:
        fb = self.melter.frame() if self.melter.ready else None
        img = self.ref.frame(fb)
        if img is None:
            img = self._seed_frame
        if img is None:
            return None
        return encode_jpeg(fit(img, *self.size), 82)

    async def _run(self):
        tasks = set()
        try:
            while True:
                t0 = time.monotonic()
                await self._sem.acquire()
                try:
                    job = self._prepare()
                except Exception as e:
                    self._sem.release()
                    self._status(f"live: {e}")
                    await asyncio.sleep(1.0)
                    continue
                if job is None:
                    self._sem.release()
                    await asyncio.sleep(0.5)
                    continue
                t = asyncio.get_running_loop().create_task(self._one(*job))
                tasks.add(t)
                t.add_done_callback(tasks.discard)
                await asyncio.sleep(max(0.0, 1.0 / self.settings["fps"] - (time.monotonic() - t0)))
        finally:
            for t in tasks:
                t.cancel()

    def _prepare(self):
        prompt, palette, seed = self.prompt_fn()
        if not prompt:
            self._status("live: waiting for the room to say something")
            return None
        ref = self.reference_jpeg()
        if ref is None:
            return None
        self._seq += 1
        now = time.monotonic()
        self._walk += self.settings["evolve"] * (now - self._walk_t) if self._walk_t else 0.0
        self._walk_t = now
        return self._seq, ref, prompt, palette, seed, self._walk

    async def _one(self, seq, ref, prompt, palette, seed, walk=0.0):
        t0 = time.monotonic()
        try:
            self.stats["sent"] += 1
            data = await self.backend.img2img(ref, prompt, self.settings["strength"], seed, palette, walk=walk)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self.stats["failed"] += 1
            self.error = str(e)
            self._status(f"live: {self.backend.name} failed: {e}")
            await asyncio.sleep(1.0)  # back off a little on errors
            return
        finally:
            self._sem.release()
        if seq < self._shown:  # a newer keyframe is already showing
            self.stats["dropped"] += 1
            return
        if not await asyncio.to_thread(self.melter.push, data):
            self.stats["failed"] += 1
            return
        self._shown = seq
        now = time.monotonic()
        self.error = ""
        self.stats["shown"] += 1
        self.stats["ms"] = int((now - t0) * 1000)
        self._shown_times = [x for x in self._shown_times if now - x < 5.0] + [now]
        self.stats["fps"] = round(len(self._shown_times) / 5.0, 2) if len(self._shown_times) > 1 else 0.0
        self._status(f"live: {self.stats['fps']} keyframes/s, {self.stats['ms']} ms each ({self.backend.name})")

    def _status(self, s):
        try:
            self.on_status(s)
        except Exception:
            pass
