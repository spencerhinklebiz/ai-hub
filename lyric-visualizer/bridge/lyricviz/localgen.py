"""Free, local AI keyframes on an ordinary laptop processor (no graphics card, no cloud, no per-image cost).

Runs a one-step distilled Stable Diffusion model (SDXS-512 by default, or SD-Turbo) through Intel's
OpenVINO runtime, which is fast on Intel CPUs including older Intel MacBooks. No PyTorch needed.

    pip install openvino transformers huggingface_hub
    python -m lyricviz --live-backend local          # downloads the model (~3 GB) the first time

Image-to-image in one network pass: the reference picture is encoded, noised to a level set by
`strength` (0 = keep the reference, 1 = ignore it), denoised once with the room's prompt, decoded.
One-step models only repaint at high noise levels, so strength maps onto timesteps 700-999, and
above 0.7 the reference itself fades until 1.0 is plain text-to-image.
The tiny TAESD autoencoder replaces the full one by default: on a 4-core CPU a 512x320 keyframe
takes ~0.25 s instead of ~1 s.
The noise walks slowly (see LocalSD.noise), so the picture keeps evolving in small related steps
rather than flickering between unrelated images or freezing on one; the melt fills the gaps. Prompt embeddings are cached, so a new prompt costs one extra
text-encoder pass and every other keyframe costs encoder + one UNet pass + decoder.
"""
from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from pathlib import Path

import numpy as np

log = logging.getLogger("lyricviz")

MODELS = {
    "sdxs": "rupeshs/sdxs-512-0.9-openvino",  # ~3 GB, fastest; made for one step
    "sd-turbo": "rupeshs/sd-turbo-openvino",  # ~5 GB, a bit richer, about twice as slow
    "taesd": "rupeshs/taesd-ov",  # 5 MB tiny image encoder/decoder: ~10x faster than the full one, nearly as good
}
VAE_SCALE = 0.18215


def model_dir(name: str) -> Path:
    if os.path.isdir(name):
        return Path(name)
    repo = MODELS.get(name, name)
    root = Path(os.environ.get("LYRICVIZ_MODELS", Path.home() / ".lyricviz" / "models"))
    return root / repo.split("/")[-1]


def ensure_model(name: str) -> Path:
    """The model's folder, downloading it from Hugging Face the first time."""
    d = model_dir(name)
    if (d / "unet" / "openvino_model.xml").exists() or (d / "vae_decoder" / "openvino_model.xml").exists():
        return d
    from huggingface_hub import snapshot_download
    log.info("downloading %s to %s (one time, a few GB)…", MODELS.get(name, name), d)
    snapshot_download(MODELS.get(name, name), local_dir=str(d), allow_patterns=["*.json", "*.txt", "*.xml", "*.bin"])
    return d


class LocalSD:
    """A one-step Stable Diffusion img2img/txt2img pipeline on OpenVINO (CPU by default)."""

    def __init__(self, folder, width=576, height=320, device="CPU", threads=None, vae_folder=None):
        import openvino as ov
        from transformers import CLIPTokenizer

        self.dir = Path(folder)
        self.w, self.h = int(width) // 64 * 64, int(height) // 64 * 64
        self.lw, self.lh = self.w // 8, self.h // 8
        core = ov.Core()
        cfg = {"PERFORMANCE_HINT": "LATENCY"}
        if threads:
            cfg["INFERENCE_NUM_THREADS"] = int(threads)
        t0 = time.monotonic()
        self.tok = CLIPTokenizer.from_pretrained(str(self.dir / "tokenizer"))

        def load(sub, shapes):
            m = core.read_model(str((sub if isinstance(sub, Path) else self.dir / sub) / "openvino_model.xml"))
            m.reshape({m.input(k).get_any_name(): v for k, v in shapes.items()})  # static shapes run faster
            return core.compile_model(m, device, cfg)

        self.text = load("text_encoder", {0: [1, 77]})
        unet_m = core.read_model(str(self.dir / "unet" / "openvino_model.xml"))
        shapes = {}
        for p in unet_m.inputs:
            n = p.get_any_name()
            if n == "sample":
                shapes[n] = [1, 4, self.lh, self.lw]
            elif n == "encoder_hidden_states":
                shapes[n] = [1, 77, 1024]
            elif n == "timestep":
                shapes[n] = [1] if p.get_partial_shape().rank.get_length() == 1 else []
        unet_m.reshape(shapes)
        self.unet = core.compile_model(unet_m, device, cfg)
        self.ts_type = np.int64 if "i64" in str(self.unet.input("timestep").get_element_type()) else np.float32
        self.ts_scalar = self.unet.input("timestep").get_partial_shape().rank.get_length() == 0
        vae = Path(vae_folder) if vae_folder else self.dir
        self.tiny = vae != self.dir
        self.enc = load(vae / "vae_encoder", {0: [1, 3, self.h, self.w]})
        self.dec = load(vae / "vae_decoder", {0: [1, 4, self.lh, self.lw]})
        betas = np.linspace(0.00085 ** 0.5, 0.012 ** 0.5, 1000, dtype=np.float64) ** 2
        self.abar = np.cumprod(1.0 - betas)
        self._emb: dict[str, np.ndarray] = {}
        self._noise: dict[int, np.ndarray] = {}
        self.lock = threading.Lock()  # OpenVINO requests aren't shared between threads
        self.load_s = time.monotonic() - t0
        self.stats = {"text_ms": 0.0, "enc_ms": 0.0, "unet_ms": 0.0, "dec_ms": 0.0, "total_ms": 0.0}

    # ---- pieces
    def embed(self, prompt: str) -> np.ndarray:
        e = self._emb.get(prompt)
        if e is None:
            t0 = time.monotonic()
            ids = self.tok(prompt, padding="max_length", max_length=77, truncation=True, return_tensors="np").input_ids
            e = self.text(ids.astype(np.int64))[0].astype(np.float32)
            self.stats["text_ms"] = (time.monotonic() - t0) * 1000
            if len(self._emb) > 32:
                self._emb.pop(next(iter(self._emb)))
            self._emb[prompt] = e
        return e

    def noise(self, seed: int, walk: float = 0.0) -> np.ndarray:
        """The starting noise. `walk` moves it smoothly through an endless chain of noise patterns:
        1.0 = a completely new pattern, 0.1 = a small step. Small steps give a picture that keeps
        drifting and reshaping while staying related to the frame before, which is what the melt needs."""
        if not walk:
            return self._base_noise(seed)
        k = int(np.floor(walk))
        f = float(walk - k)
        a, b = self._base_noise(seed + k), self._base_noise(seed + k + 1)
        # cos/sin blend keeps the noise at unit variance all the way through (a straight mix would fade it)
        return (a * np.cos(f * np.pi / 2) + b * np.sin(f * np.pi / 2)).astype(np.float32)

    def _base_noise(self, seed: int) -> np.ndarray:
        n = self._noise.get(seed)
        if n is None:
            n = np.random.default_rng(seed & 0xFFFFFFFF).standard_normal((1, 4, self.lh, self.lw)).astype(np.float32)
            if len(self._noise) > 16:
                self._noise.pop(next(iter(self._noise)))
            self._noise[seed] = n
        return n

    def encode(self, rgb: np.ndarray) -> np.ndarray:
        """HxWx3 uint8 RGB at the working size -> scaled latent."""
        x = (rgb.astype(np.float32) / 127.5 - 1.0).transpose(2, 0, 1)[None]
        out = self.enc(x)[0]
        if out.shape[1] == 8:  # (mean, logvar): use the mean
            out = out[:, :4]
        return out if self.tiny else out * VAE_SCALE  # TAESD works in the scaled latent space already

    def decode(self, lat: np.ndarray) -> np.ndarray:
        img = self.dec(lat if self.tiny else lat / VAE_SCALE)[0][0]
        return ((np.clip(img, -1, 1) + 1) * 127.5).transpose(1, 2, 0).round().astype(np.uint8)

    @staticmethod
    def schedule(strength: float) -> tuple[int, float]:
        """strength 0..1 -> (timestep, how much of the reference to keep). See the module docstring."""
        s = min(1.0, max(0.0, float(strength)))
        if s <= 0.7:
            return int(round(700 + 299 * s / 0.7)), 1.0
        return 999, max(0.0, 1.0 - (s - 0.7) / 0.3)

    # ---- the whole thing
    def generate(self, prompt: str, image_rgb: np.ndarray | None = None, strength: float = 0.6, seed: int = 0,
                 walk: float = 0.0) -> np.ndarray:
        """One keyframe: HxWx3 uint8 RGB at (self.h, self.w). Without an image it's plain text-to-image."""
        with self.lock:
            t_all = time.monotonic()
            emb = self.embed(prompt)
            noise = self.noise(seed, walk)
            if image_rgb is None:
                t, lat = 999, noise
                ab = self.abar[t]
            else:
                t0 = time.monotonic()
                z0 = self.encode(image_rgb)
                self.stats["enc_ms"] = (time.monotonic() - t0) * 1000
                t, keep = self.schedule(strength)
                ab = self.abar[t]
                lat = (np.sqrt(ab) * keep * z0 + np.sqrt(1 - ab) * noise).astype(np.float32)
            ts = np.array(t, dtype=self.ts_type) if self.ts_scalar else np.array([t], dtype=self.ts_type)
            t0 = time.monotonic()
            eps = self.unet({"sample": lat, "timestep": ts, "encoder_hidden_states": emb})[0]
            self.stats["unet_ms"] = (time.monotonic() - t0) * 1000
            x0 = ((lat - np.sqrt(1 - ab) * eps) / np.sqrt(ab)).astype(np.float32)
            t0 = time.monotonic()
            out = self.decode(x0)
            self.stats["dec_ms"] = (time.monotonic() - t0) * 1000
            self.stats["total_ms"] = (time.monotonic() - t_all) * 1000
            return out


class LocalBackend:
    """Live-mode backend: free AI keyframes on this machine's processor (see module docstring)."""
    ai = True
    default_strength = 0.8  # keeps the reference's layout, repaints everything else
    max_inflight = 1  # the processor is the bottleneck; queueing more only adds latency

    def __init__(self, model="sdxs", width=576, height=320, device="CPU", threads=None, vae="taesd"):
        self.model, self.size, self.device, self.threads, self.vae = model, (width, height), device, threads, vae
        self.sd: LocalSD | None = None
        self.name = f"local {model}"
        self._loading = None

    def _load(self):
        if self.sd is None:
            tiny = ensure_model(self.vae) if self.vae and self.vae != "full" else None
            self.sd = LocalSD(ensure_model(self.model), *self.size, device=self.device, threads=self.threads, vae_folder=tiny)
            log.info("local image model ready in %.1f s (%dx%d)", self.sd.load_s, self.sd.w, self.sd.h)
        return self.sd

    async def warm(self):
        """Load (and if needed download) the model without blocking the show."""
        if self._loading is None:
            self._loading = asyncio.get_running_loop().run_in_executor(None, self._load)
        return await self._loading

    async def img2img(self, image: bytes, prompt: str, strength: float, seed: int, palette=(), walk: float = 0.0) -> bytes:
        sd = await self.warm()
        return await asyncio.to_thread(self._run, sd, image, prompt, strength, seed, walk)

    @staticmethod
    def _run(sd, image, prompt, strength, seed, walk=0.0):
        from .melt import cv2
        from .stream import encode_jpeg, fit
        bgr = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_COLOR) if image else None
        rgb = None if bgr is None else cv2.cvtColor(fit(bgr, sd.w, sd.h), cv2.COLOR_BGR2RGB)
        out = sd.generate(prompt, rgb, strength, seed, walk)
        return encode_jpeg(cv2.cvtColor(out, cv2.COLOR_RGB2BGR), 88)
