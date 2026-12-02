"""Free, local AI keyframes: no cloud, no per-image cost.

One-step distilled Stable Diffusion (SDXS-512 by default) with a tiny image encoder/decoder, on
whichever engine suits the machine:

  openvino  Intel CPUs (and any x86 Mac/PC). No PyTorch. Fast on chips with AVX-512/AMX.
  coreml    Apple Silicon. Runs on the Neural Engine, which is otherwise idle during a show, so the
            GPU stays free for Resolume. The model is converted once on the Mac (a few minutes).
  torch     PyTorch: Apple GPU ("mps"), NVIDIA ("cuda", e.g. a rented cloud GPU) or CPU.

    pip install -r bridge/requirements-live.txt      (+ requirements-apple.txt on an M1/M2/M3 Mac)
    python -m lyricviz                                # picks the engine; downloads the model once

Image-to-image in one network pass: the reference picture is encoded, noised to a level set by
`strength` (0 = keep the reference, 1 = ignore it), denoised once with the room's prompt, decoded.
One-step models only repaint at high noise levels, so strength maps onto timesteps 700-999, and
above 0.7 the reference itself fades until 1.0 is plain text-to-image.
The noise walks slowly (see LocalSD.noise), so the picture keeps evolving in small related steps
rather than flickering between unrelated images or freezing on one; the melt fills the gaps.
Prompt embeddings are cached: a new prompt costs one text-encoder pass, every other keyframe costs
encoder + one UNet pass + decoder.
"""
from __future__ import annotations

import asyncio
import logging
import os
import platform
import threading
import time
from pathlib import Path

import numpy as np

log = logging.getLogger("lyricviz")

MODELS = {
    "sdxs": "rupeshs/sdxs-512-0.9-openvino",  # OpenVINO, ~3 GB, fastest; made for one step
    "sd-turbo": "rupeshs/sd-turbo-openvino",  # OpenVINO, ~5 GB, a bit richer, about twice as slow
    "taesd": "rupeshs/taesd-ov",  # OpenVINO tiny encoder/decoder (5 MB): ~10x faster than the full one
    "sdxs-pt": "IDKiro/sdxs-512-0.9",  # PyTorch original (for torch and Core ML); ships its own tiny VAE
}
PT_PATTERNS = ["*.json", "*.txt", "unet/*.safetensors", "vae/*.safetensors", "text_encoder/model.safetensors"]
VAE_SCALE = 0.18215
# Sizes the resource manager steps between (multiples of 64, 16:9-ish). Core ML models are built for exactly these.
SIZES = [(576, 320), (448, 256), (384, 192)]


def models_root() -> Path:
    return Path(os.environ.get("LYRICVIZ_MODELS", Path.home() / ".lyricviz" / "models"))


def model_dir(name: str) -> Path:
    if os.path.isdir(name):
        return Path(name)
    return models_root() / MODELS.get(name, name).split("/")[-1]


def ensure_model(name: str) -> Path:
    """The model's folder, downloading it from Hugging Face the first time."""
    d = model_dir(name)
    if any((d / sub / f).exists() for sub in ("unet", "vae_decoder") for f in ("openvino_model.xml", "config.json")):
        return d
    from huggingface_hub import snapshot_download
    repo = MODELS.get(name, name)
    log.info("downloading %s to %s (one time, a few GB)…", repo, d)
    pats = PT_PATTERNS if name.endswith("-pt") else ["*.json", "*.txt", "*.xml", "*.bin"]
    snapshot_download(repo, local_dir=str(d), allow_patterns=pats)
    return d


def snap(w: int, h: int) -> tuple[int, int]:
    return max(64, int(w) // 64 * 64), max(64, int(h) // 64 * 64)


def is_apple_silicon() -> bool:
    return platform.system() == "Darwin" and platform.machine() == "arm64"


def best_engine() -> str:
    """What to use on this machine when the user doesn't say."""
    if is_apple_silicon():
        try:
            import coremltools  # noqa: F401
            import torch  # noqa: F401  (needed once, to convert)
            return "coreml"
        except ImportError:
            pass
    try:
        import openvino  # noqa: F401
        return "openvino"
    except ImportError:
        pass
    try:
        import torch
        if torch.cuda.is_available() or (hasattr(torch.backends, "mps") and torch.backends.mps.is_available()):
            return "torch"
    except ImportError:
        pass
    return "openvino"


# --------------------------------------------------------------------------- engines
class Engine:
    """Four numpy-in/numpy-out steps. `tiny`: the VAE works in the scaled latent space (TAESD)."""
    name = "engine"
    tiny = True
    flexible = False  # True if any size works without rebuilding

    def text(self, ids: np.ndarray) -> np.ndarray: ...
    def encode(self, x: np.ndarray) -> np.ndarray: ...
    def unet(self, lat: np.ndarray, t: int, emb: np.ndarray) -> np.ndarray: ...
    def decode(self, z: np.ndarray) -> np.ndarray: ...
    def resize(self, w: int, h: int): ...
    def tokenizer_dir(self) -> Path: ...


class OpenVINOEngine(Engine):
    name = "openvino"

    def __init__(self, folder, vae_folder=None, width=576, height=320, device="CPU", threads=None):
        import openvino as ov
        self.core = ov.Core()
        self.dir = Path(folder)
        self.vae = Path(vae_folder) if vae_folder else self.dir
        self.tiny = self.vae != self.dir
        self.device, self.threads = device, threads
        self.name = f"openvino {device.lower()}"
        self._text = self._compile(self.dir / "text_encoder", {0: [1, 77]})
        self.resize(width, height)

    def tokenizer_dir(self):
        return self.dir / "tokenizer"

    def _cfg(self):
        cfg = {"PERFORMANCE_HINT": "LATENCY"}
        if self.threads:
            cfg["INFERENCE_NUM_THREADS"] = int(self.threads)
        return cfg

    def _compile(self, sub, shapes):
        m = self.core.read_model(str(sub / "openvino_model.xml"))
        m.reshape({m.input(k).get_any_name(): v for k, v in shapes.items()})  # static shapes run faster
        return self.core.compile_model(m, self.device, self._cfg())

    def resize(self, w, h, threads=None):
        if threads is not None:
            self.threads = threads
        self.w, self.h = snap(w, h)
        lw, lh = self.w // 8, self.h // 8
        um = self.core.read_model(str(self.dir / "unet" / "openvino_model.xml"))
        shapes = {}
        for p in um.inputs:
            n = p.get_any_name()
            if n == "sample":
                shapes[n] = [1, 4, lh, lw]
            elif n == "encoder_hidden_states":
                shapes[n] = [1, 77, 1024]
            elif n == "timestep":
                shapes[n] = [1] if p.get_partial_shape().rank.get_length() == 1 else []
        um.reshape(shapes)
        unet = self.core.compile_model(um, self.device, self._cfg())
        ts_in = unet.input("timestep")
        self.ts_type = np.int64 if "i64" in str(ts_in.get_element_type()) else np.float32
        self.ts_scalar = ts_in.get_partial_shape().rank.get_length() == 0
        self._unet = unet
        self._enc = self._compile(self.vae / "vae_encoder", {0: [1, 3, self.h, self.w]})
        self._dec = self._compile(self.vae / "vae_decoder", {0: [1, 4, lh, lw]})

    def text(self, ids):
        return self._text(ids.astype(np.int64))[0].astype(np.float32)

    def encode(self, x):
        out = self._enc(x)[0]
        return out[:, :4] if out.shape[1] == 8 else out  # (mean, logvar): use the mean

    def unet(self, lat, t, emb):
        ts = np.array(t, dtype=self.ts_type) if self.ts_scalar else np.array([t], dtype=self.ts_type)
        return self._unet({"sample": lat, "timestep": ts, "encoder_hidden_states": emb})[0]

    def decode(self, z):
        return self._dec(z)[0]


class TorchEngine(Engine):
    """PyTorch on "mps" (Apple GPU), "cuda" (NVIDIA) or "cpu". Any size, no rebuild."""
    flexible = True

    def __init__(self, folder, device=None, threads=None):
        import torch
        from diffusers import AutoencoderTiny, UNet2DConditionModel
        from transformers import CLIPTextModel
        self.torch = torch
        if device is None:
            device = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
        if threads and device == "cpu":
            torch.set_num_threads(int(threads))
        self.device = device
        self.dtype = torch.float16 if device in ("cuda", "mps") else torch.float32
        self.dir = Path(folder)
        self.name = f"torch {device}"
        kw = {"torch_dtype": self.dtype}
        self.text_model = CLIPTextModel.from_pretrained(str(self.dir / "text_encoder"), **kw).to(device).eval()
        self.unet_model = UNet2DConditionModel.from_pretrained(str(self.dir / "unet"), **kw).to(device).eval()
        self.vae_model = AutoencoderTiny.from_pretrained(str(self.dir / "vae"), **kw).to(device).eval()
        self.w, self.h = SIZES[0]

    def tokenizer_dir(self):
        return self.dir / "tokenizer"

    def resize(self, w, h, threads=None):
        self.w, self.h = snap(w, h)
        if threads and self.device == "cpu":
            self.torch.set_num_threads(int(threads))

    def _t(self, a, dtype=None):
        return self.torch.from_numpy(np.ascontiguousarray(a)).to(self.device, dtype or self.dtype)

    def _np(self, t):
        return t.float().cpu().numpy()

    def text(self, ids):
        with self.torch.inference_mode():
            return self._np(self.text_model(self.torch.from_numpy(ids.astype(np.int64)).to(self.device))[0])

    def encode(self, x):
        with self.torch.inference_mode():
            return self._np(self.vae_model.encode(self._t(x)).latents)

    def unet(self, lat, t, emb):
        with self.torch.inference_mode():
            ts = self.torch.tensor([t], device=self.device)
            return self._np(self.unet_model(self._t(lat), ts, encoder_hidden_states=self._t(emb)).sample)

    def decode(self, z):
        with self.torch.inference_mode():
            return self._np(self.vae_model.decode(self._t(z)).sample)


class CoreMLEngine(Engine):
    """Apple Neural Engine (or GPU) through Core ML. Models are converted once from the PyTorch weights
    (needs torch + coremltools, a few minutes, ~4 GB of memory while converting) and cached.

    compute: "ne" = Neural Engine + CPU (leaves the GPU to Resolume; the default), "gpu" = GPU + CPU,
    "all" = let Core ML decide.
    """
    flexible = False

    def __init__(self, folder, cache=None, compute="ne", width=576, height=320):
        import coremltools as ct
        self.ct = ct
        self.dir = Path(folder)
        self.cache = Path(cache) if cache else self.dir / "coreml"
        self.compute = compute
        self.name = f"coreml {compute}"
        units = {"ne": ct.ComputeUnit.CPU_AND_NE, "gpu": ct.ComputeUnit.CPU_AND_GPU, "all": ct.ComputeUnit.ALL}[compute]
        if not all((self.cache / f"{p}.mlpackage").exists() for p in ("text", "unet", "enc", "dec")):
            convert_coreml(self.dir, self.cache)
        load = lambda p: ct.models.MLModel(str(self.cache / f"{p}.mlpackage"), compute_units=units)  # noqa: E731
        self._text, self._unet, self._enc, self._dec = load("text"), load("unet"), load("enc"), load("dec")
        self.resize(width, height)

    def tokenizer_dir(self):
        return self.dir / "tokenizer"

    def resize(self, w, h, threads=None):
        w, h = snap(w, h)
        if (w, h) not in SIZES:  # the models were built for exactly these sizes
            w, h = min(SIZES, key=lambda s: abs(s[0] * s[1] - w * h))
        self.w, self.h = w, h

    def text(self, ids):
        return self._text.predict({"ids": ids.astype(np.int32)})["emb"].astype(np.float32)

    def encode(self, x):
        return self._enc.predict({"x": x.astype(np.float32)})["z"].astype(np.float32)

    def unet(self, lat, t, emb):
        return self._unet.predict({"sample": lat.astype(np.float32), "t": np.array([t], np.float32),
                                   "emb": emb.astype(np.float32)})["eps"].astype(np.float32)

    def decode(self, z):
        return self._dec.predict({"z": z.astype(np.float32)})["img"].astype(np.float32)


def convert_coreml(folder, out, sizes=SIZES, parts=("text", "unet", "enc", "dec")):
    """PyTorch SDXS -> four Core ML packages (float16, enumerated sizes). Runs on macOS or Linux."""
    import coremltools as ct
    import torch
    from diffusers import AutoencoderTiny, UNet2DConditionModel
    from transformers import CLIPTextModel

    folder, out = Path(folder), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    log.info("converting the image model for the Neural Engine (one time, a few minutes)…")

    def save(name, module, examples, inputs, outputs):
        with torch.inference_mode():
            traced = torch.jit.trace(module.eval(), examples, strict=False)
        m = ct.convert(traced, inputs=inputs, outputs=[ct.TensorType(name=o) for o in outputs], convert_to="mlprogram",
                       compute_precision=ct.precision.FLOAT16, minimum_deployment_target=ct.target.macOS13)
        m.save(str(out / f"{name}.mlpackage"))
        log.info("  %s done (%.0f s)", name, time.monotonic() - t0)

    lat_shapes = [(1, 4, h // 8, w // 8) for w, h in sizes]
    img_shapes = [(1, 3, h, w) for w, h in sizes]
    if "text" in parts:
        te = CLIPTextModel.from_pretrained(str(folder / "text_encoder"), torch_dtype=torch.float32)

        class T(torch.nn.Module):
            def __init__(s, m):
                super().__init__(); s.m = m

            def forward(s, ids):
                return s.m(ids, return_dict=False)[0]
        save("text", T(te), (torch.zeros(1, 77, dtype=torch.int32),), [ct.TensorType("ids", shape=(1, 77), dtype=np.int32)], ["emb"])
        del te
    if "unet" in parts:
        un = UNet2DConditionModel.from_pretrained(str(folder / "unet"), torch_dtype=torch.float32)

        class U(torch.nn.Module):
            def __init__(s, m):
                super().__init__(); s.m = m

            def forward(s, sample, t, emb):
                return s.m(sample, t, encoder_hidden_states=emb, return_dict=False)[0]
        ex = (torch.zeros(lat_shapes[0]), torch.tensor([999.0]), torch.zeros(1, 77, 1024))
        save("unet", U(un), ex, [ct.TensorType("sample", shape=ct.EnumeratedShapes(shapes=lat_shapes)),
                                 ct.TensorType("t", shape=(1,)), ct.TensorType("emb", shape=(1, 77, 1024))], ["eps"])
        del un
    vae = AutoencoderTiny.from_pretrained(str(folder / "vae"), torch_dtype=torch.float32)

    class E(torch.nn.Module):
        def __init__(s, m):
            super().__init__(); s.m = m

        def forward(s, x):
            return s.m.encode(x, return_dict=False)[0]

    class D(torch.nn.Module):
        def __init__(s, m):
            super().__init__(); s.m = m

        def forward(s, z):
            return s.m.decode(z, return_dict=False)[0]
    if "enc" in parts:
        save("enc", E(vae), (torch.zeros(img_shapes[0]),), [ct.TensorType("x", shape=ct.EnumeratedShapes(shapes=img_shapes))], ["z"])
    if "dec" in parts:
        save("dec", D(vae), (torch.zeros(lat_shapes[0]),), [ct.TensorType("z", shape=ct.EnumeratedShapes(shapes=lat_shapes))], ["img"])
    return out


# --------------------------------------------------------------------------- the pipeline
class LocalSD:
    """One-step Stable Diffusion img2img/txt2img on any Engine (OpenVINO by default, for compatibility)."""

    def __init__(self, folder=None, width=576, height=320, device="CPU", threads=None, vae_folder=None, engine=None):
        from transformers import CLIPTokenizer
        t0 = time.monotonic()
        self.engine = engine or OpenVINOEngine(folder, vae_folder, width, height, device, threads)
        self.engine.resize(width, height) if engine is not None else None
        self.tok = CLIPTokenizer.from_pretrained(str(self.engine.tokenizer_dir()))
        betas = np.linspace(0.00085 ** 0.5, 0.012 ** 0.5, 1000, dtype=np.float64) ** 2
        self.abar = np.cumprod(1.0 - betas)
        self._emb: dict[str, np.ndarray] = {}
        self._noise: dict[int, np.ndarray] = {}
        self.lock = threading.Lock()  # one picture at a time per engine
        self.load_s = time.monotonic() - t0
        self.stats = {"text_ms": 0.0, "enc_ms": 0.0, "unet_ms": 0.0, "dec_ms": 0.0, "total_ms": 0.0}

    @property
    def w(self):
        return self.engine.w

    @property
    def h(self):
        return self.engine.h

    @property
    def lw(self):
        return self.engine.w // 8

    @property
    def lh(self):
        return self.engine.h // 8

    def resize(self, w, h, threads=None):
        """Change the picture size (and CPU threads, where the engine has them). Safe between pictures."""
        with self.lock:
            self.engine.resize(w, h, threads)
            self._noise.clear()

    def drop_caches(self):
        """Free a little memory under pressure."""
        with self.lock:
            self._emb.clear()
            self._noise.clear()

    # ---- pieces
    def embed(self, prompt: str) -> np.ndarray:
        e = self._emb.get(prompt)
        if e is None:
            t0 = time.monotonic()
            ids = self.tok(prompt, padding="max_length", max_length=77, truncation=True, return_tensors="np").input_ids
            e = self.engine.text(ids)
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
        key = (seed, self.lh, self.lw)
        n = self._noise.get(key)
        if n is None:
            n = np.random.default_rng(seed & 0xFFFFFFFF).standard_normal((1, 4, self.lh, self.lw)).astype(np.float32)
            if len(self._noise) > 16:
                self._noise.pop(next(iter(self._noise)))
            self._noise[key] = n
        return n

    def encode(self, rgb: np.ndarray) -> np.ndarray:
        """HxWx3 uint8 RGB at the working size -> scaled latent."""
        x = (rgb.astype(np.float32) / 127.5 - 1.0).transpose(2, 0, 1)[None]
        out = self.engine.encode(x)
        return out if self.engine.tiny else out * VAE_SCALE  # TAESD works in the scaled latent space already

    def decode(self, lat: np.ndarray) -> np.ndarray:
        img = self.engine.decode(lat if self.engine.tiny else lat / VAE_SCALE)[0]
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
            t0 = time.monotonic()
            eps = self.engine.unet(lat, t, emb)
            self.stats["unet_ms"] = (time.monotonic() - t0) * 1000
            x0 = ((lat - np.sqrt(1 - ab) * eps) / np.sqrt(ab)).astype(np.float32)
            t0 = time.monotonic()
            out = self.decode(x0)
            self.stats["dec_ms"] = (time.monotonic() - t0) * 1000
            self.stats["total_ms"] = (time.monotonic() - t_all) * 1000
            return out


def make_engine(kind: str, model="sdxs", vae="taesd", width=576, height=320, device=None, threads=None, compute="ne"):
    kind = best_engine() if kind in (None, "", "auto") else kind
    if kind == "openvino":
        tiny = ensure_model(vae) if vae and vae != "full" else None
        return OpenVINOEngine(ensure_model(model), tiny, width, height, device or "CPU", threads)
    pt = ensure_model("sdxs-pt" if model == "sdxs" else model)
    if kind == "torch":
        return TorchEngine(pt, device, threads)
    if kind == "coreml":
        return CoreMLEngine(pt, compute=compute, width=width, height=height)
    raise ValueError(f"unknown engine {kind!r} (openvino, coreml, torch)")


class LocalBackend:
    """Live-mode backend: free AI keyframes on this machine (see module docstring)."""
    ai = True
    default_strength = 0.8  # keeps the reference's layout, repaints everything else
    max_inflight = 1  # the chip is the bottleneck; queueing more only adds latency

    def __init__(self, model="sdxs", width=576, height=320, device="CPU", threads=None, vae="taesd", engine="openvino",
                 compute="ne"):
        self.model, self.size, self.device, self.threads, self.vae = model, snap(width, height), device, threads, vae
        self.engine_kind, self.compute = engine, compute
        self.sd: LocalSD | None = None
        self.name = f"local {model}"
        self._loading = None
        self._lock = threading.Lock()  # resizing recompiles the model: never while a picture is being made

    def _load(self):
        if self.sd is None:
            eng = make_engine(self.engine_kind, self.model, self.vae, *self.size,
                              device=None if self.engine_kind != "openvino" else self.device, threads=self.threads,
                              compute=self.compute)
            self.sd = LocalSD(engine=eng, width=self.size[0], height=self.size[1])
            self.name = f"local {self.model} ({eng.name})"
            log.info("local image model ready in %.1f s (%dx%d, %s)", self.sd.load_s, self.sd.w, self.sd.h, eng.name)
        return self.sd

    async def warm(self):
        """Load (and if needed download/convert) the model without blocking the show."""
        if self._loading is None:
            self._loading = asyncio.get_running_loop().run_in_executor(None, self._load)
        return await self._loading

    # ---- resource manager hooks
    async def set_size(self, w, h, threads=None):
        self.size = snap(w, h)
        if threads is not None:
            self.threads = threads
        if self.sd is not None:
            def resize():
                with self._lock:
                    self.sd.resize(*self.size, threads)
            await asyncio.to_thread(resize)

    def drop_caches(self):
        if self.sd is not None:
            self.sd.drop_caches()

    async def img2img(self, image: bytes, prompt: str, strength: float, seed: int, palette=(), walk: float = 0.0) -> bytes:
        sd = await self.warm()
        def run():
            with self._lock:
                return self._run(sd, image, prompt, strength, seed, walk)
        return await asyncio.to_thread(run)

    @staticmethod
    def _run(sd, image, prompt, strength, seed, walk=0.0):
        from .melt import cv2
        from .stream import encode_jpeg, fit
        bgr = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_COLOR) if image else None
        rgb = None if bgr is None else cv2.cvtColor(fit(bgr, sd.w, sd.h), cv2.COLOR_BGR2RGB)
        out = sd.generate(prompt, rgb, strength, seed, walk)
        return encode_jpeg(cv2.cvtColor(out, cv2.COLOR_RGB2BGR), 88)


def main(argv=None):
    """python -m lyricviz.localgen bench|convert: try the engines on this machine before a show."""
    import argparse
    ap = argparse.ArgumentParser(prog="lyricviz.localgen")
    ap.add_argument("what", choices=["bench", "convert"], help="bench: pictures/s per size; convert: build the Core ML models now")
    ap.add_argument("--engine", default="auto", help="auto, openvino, coreml, torch")
    ap.add_argument("--compute", default="ne", help="Core ML: ne, gpu, all")
    ap.add_argument("--threads", type=int, default=None)
    ap.add_argument("--frames", type=int, default=12)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    if args.what == "convert":
        folder = ensure_model("sdxs-pt")
        convert_coreml(folder, folder / "coreml")
        print("Core ML models ready in", folder / "coreml")
        return
    eng = make_engine(args.engine, width=SIZES[0][0], height=SIZES[0][1], threads=args.threads, compute=args.compute)
    sd = LocalSD(engine=eng, width=SIZES[0][0], height=SIZES[0][1])
    print(f"engine {eng.name}, loaded in {sd.load_s:.1f} s")
    rng = np.random.default_rng(1)
    for w, h in SIZES:
        sd.resize(w, h, args.threads)
        ref = rng.integers(0, 255, (h, w, 3), dtype=np.uint8)
        sd.generate("a glowing jellyfish in a dark ocean, painterly", ref, 0.8, 1)  # warm up
        t0 = time.perf_counter()
        for k in range(args.frames):
            sd.generate("a glowing jellyfish in a dark ocean, painterly", ref, 0.8, 1, walk=k * 0.1)
        dt = (time.perf_counter() - t0) / args.frames
        print(f"  {w}x{h}: {1 / dt:.1f} pictures/s ({dt * 1000:.0f} ms each)")


if __name__ == "__main__":
    main()
