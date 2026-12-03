"""python -m roomviz  — start Room Visuals."""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
from pathlib import Path

from aiohttp import web

from . import __version__
from .fonts import BUNDLED, FontBook
from .hub import Hub
from .server import build_app, lan_ip, make_cert

log = logging.getLogger("roomviz")


def parse_target(s: str):
    host, _, port = s.rpartition(":")
    return (host or "127.0.0.1", int(port))


def local_available() -> bool:
    """Is there an engine for the free local model? (OpenVINO, or torch + coremltools on Apple Silicon)"""
    import importlib.util as u
    if not u.find_spec("transformers"):
        return False
    return bool(u.find_spec("openvino") or u.find_spec("torch"))


def start_ai_process(args, w, h):
    """Run the AI in its own low-priority process on this machine: the show apps get the CPU first, and a crash
    or memory spike in the AI can't take the bridge (and the NDI output) down with it."""
    import secrets
    import subprocess
    import sys
    from .stream import RemoteBackend
    token = secrets.token_urlsafe(24)
    port = args.ai_process_port
    cmd = [sys.executable, "-m", "roomviz.worker", "--host", "127.0.0.1", "--port", str(port), "--nice", "10", "--with-parent",
           "--engine", args.engine, "--compute", args.compute, "--model", args.local_model, "--size", f"{w}x{h}"]
    env = dict(os.environ, ROOMVIZ_WORKER_TOKEN=token)  # in the environment, not the command line (ps shows that)
    proc = subprocess.Popen(cmd, env=env)
    log.info("AI runs in its own low-priority process (pid %d)", proc.pid)
    backend = RemoteBackend(f"http://127.0.0.1:{port}", token, timeout=20.0, retry_after=3.0, label="AI process")
    backend.process = proc
    return backend


def make_live(args):
    """Live mode (AI keyframes from a reference, melted to smooth video), if OpenCV is installed."""
    if args.live_backend == "off":
        return None
    try:
        from .melt import Melter, cv2
        from .stream import A1111Img2Img, FalBackend, FilterBackend, LiveStream, Reference
    except ImportError as e:
        log.warning("live mode is off (%s)", e)
        return None
    if cv2 is None:
        log.warning("live mode is off: pip install opencv-python-headless")
        return None
    lw, lh = (int(x) for x in args.live_size.lower().split("x"))
    mw, mh = (int(x) for x in args.melt_size.lower().split("x"))
    kind = args.live_backend
    if kind == "auto":  # free first: the local model if an engine for it is installed
        if args.worker_url:
            kind = "remote"
        elif local_available():
            kind = "local"
        else:
            kind = "fal" if os.environ.get("FAL_KEY") else "filter"
    if kind in ("local", "remote") or args.ai_process:
        lw, lh = lw // 64 * 64, lh // 64 * 64
    if args.ai_process and kind in ("auto", "local"):
        backend = start_ai_process(args, lw, lh)
    elif kind == "remote":
        from .stream import RemoteBackend
        if not args.worker_url:
            raise SystemExit("--live-backend remote needs --worker-url")
        fallback = None
        if local_available() and not args.no_fallback:
            from .localgen import LocalBackend
            fallback = LocalBackend(args.local_model, lw, lh, device=args.local_device, vae=args.local_vae,
                                    engine=args.engine, compute=args.compute)
        backend = RemoteBackend(args.worker_url, os.environ.get("ROOMVIZ_WORKER_TOKEN", ""), args.worker_fingerprint,
                                fallback=fallback)
    elif kind == "local":
        from .localgen import LocalBackend
        backend = LocalBackend(args.local_model, lw, lh, device=args.local_device, vae=args.local_vae,
                               engine=args.engine, compute=args.compute)
    elif kind == "fal":
        backend = FalBackend(args.fal_model, steps=args.live_steps)
    elif kind == "a1111":
        backend = A1111Img2Img(args.a1111_url, steps=args.live_steps, width=lw, height=lh)
    else:
        backend = FilterBackend()
    live = LiveStream(backend, Reference(args.reference), Melter(mw, mh), prompt_fn=lambda: ("", [], 0), size=(lw, lh))
    if not getattr(backend, "ai", True):
        log.warning("live mode is using the TEST FILTER (not AI). Set FAL_KEY or pass --live-backend fal|a1111 for real images")
    return live


def start_resources(args, imaginer, ndi, hub):
    """The resource manager: caps the live AI so the show (NDI, Resolume, Lightkey) always comes first."""
    live = imaginer.live if imaginer else None
    if live is None or args.profile == "off":
        return None
    try:
        from .resources import ResourceManager, Sampler
        sampler = Sampler()
    except ImportError:
        log.warning("resource manager is off: pip install psutil")
        return None

    async def apply(lim):
        hub.preview_fps = lim["preview_fps"]
        await live.apply_limits(lim)

    def show_stats():
        d = {"ai_fps": live.stats.get("fps", 0)}
        if ndi is not None and ndi.running:
            d.update(ndi_frames=ndi.frames, ndi_late=ndi.late)
        return d

    rm = ResourceManager(apply, show_stats, sampler, profile=args.profile)
    imaginer.resources = rm

    async def loop():
        last_pub = 0.0
        while True:
            await asyncio.sleep(rm.interval)
            try:
                await rm.tick()
                now = asyncio.get_running_loop().time()
                if now - last_pub > 4:  # the director page's Resources panel
                    last_pub = now
                    await imaginer.publish_state()
            except Exception:
                log.exception("resource manager")

    rm.task = asyncio.get_running_loop().create_task(loop())
    log.info("resource manager on (%s profile)", args.profile)
    return rm


async def run(args):
    font_dir = BUNDLED
    scene = ndi = None
    fontbook = None
    try:
        from .render import Scene, family_of
        fontbook = FontBook([BUNDLED], family_of=family_of)
        if not args.no_ndi:
            w, h = (int(x) for x in args.size.lower().split("x"))
            scene = Scene(w, h, fontbook, background=args.ndi_background)
    except ImportError as e:
        log.warning("Skia isn't installed (%s): NDI output is off", e)
        fontbook = FontBook([BUNDLED])

    hub = Hub(scene=scene, osc=None, fontbook=fontbook, font_dir=font_dir)
    if True:
        from .imagine import A1111Backend, ClaudeExtrapolator, Imaginer, ProceduralBackend
        iw, ih = (int(x) for x in args.imagine_size.lower().split("x"))
        if args.imagine_backend == "a1111":
            backend = A1111Backend(args.a1111_url, iw, ih, steps=args.imagine_steps)
        else:
            backend = ProceduralBackend(iw, ih)
        live = make_live(args)
        imaginer = Imaginer(backend, ClaudeExtrapolator(args.imagine_model), broadcast=hub.imagine_broadcast,
                            scene=scene, show_card=hub.imagine_card, live=live)
        hub.imaginer = imaginer

    if scene is not None:
        from .ndi import NDIOutput
        ndi = NDIOutput(scene, name=args.ndi_name, fps=args.fps)
        if ndi.start():
            log.info("NDI source '%s' is live at %s, %d fps (%s background)", args.ndi_name, args.size, args.fps, args.ndi_background)
        else:
            log.warning("%s", ndi.error)
            log.warning("Install the NDI runtime (ndi.video/tools) or run with --no-ndi")

    resources = start_resources(args, imaginer, ndi, hub)

    def status():
        return {"ndi": bool(ndi and ndi.running), "ndi_error": ndi.error if ndi else "off",
                "controls": len(hub.controls), "outputs": len(hub.outputs)}

    app = build_app(hub, status, scene)
    if imaginer:
        imaginer.start()
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, args.host, args.port).start()
    ip = lan_ip()
    scheme, port = ("https", args.port + 1) if not args.no_https else ("http", args.port)
    print(f"\nRoom Visuals {__version__}")
    print(f"  Director (this computer):  http://localhost:{args.port}/sandbox/")
    ssl_ctx = None if args.no_https else make_cert(Path.home() / ".roomviz")
    if ssl_ctx:
        await web.TCPSite(runner, args.host, args.port + 1, ssl_context=ssl_ctx).start()
    else:
        scheme, port = "http", args.port
    print(f"  Listening phones:          {scheme}://{ip}:{port}/sandbox/?listen&name=Kitchen   (one per conversation)")
    print(f"  Output screen:             http://localhost:{args.port}/sandbox/?output   ·   NDI source '{args.ndi_name}'")
    print(f"  Image generator: {imaginer.backend.name}")
    if imaginer.live is not None:
        lv = imaginer.live
        print(f"  Live AI: {lv.backend.name}{'' if getattr(lv.backend, 'ai', True) else ' (TEST FILTER, not AI)'}, reference {lv.ref.spec}")
    print()
    try:
        await asyncio.Event().wait()
    finally:
        if resources is not None:
            resources.task.cancel()
        if True:
            await imaginer.stop()
            proc = getattr(imaginer.live.backend, "process", None) if imaginer.live is not None else None
            if proc is not None:
                proc.terminate()
        if ndi:
            ndi.stop()
        await runner.cleanup()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="roomviz", description="Room Visuals: a room's conversations become live AI images (NDI and browser)")
    ap.add_argument("--host", default="0.0.0.0", help="address to listen on (default: all, so phones can connect)")
    ap.add_argument("--port", type=int, default=8790, help="HTTP port; HTTPS uses the next one (default 8790/8791)")
    ap.add_argument("--no-https", action="store_true")
    ap.add_argument("--size", default="1920x1080", help="NDI resolution, e.g. 1920x1080 or 3840x2160")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--ndi-name", default="Room Visuals")
    ap.add_argument("--ndi-background", default="black", choices=["transparent", "black", "green", "follow"],
                    help="NDI background (default transparent)")
    ap.add_argument("--no-ndi", action="store_true")
    ap.add_argument("--imagine-backend", default="procedural", choices=["procedural", "a1111"],
                    help="sandbox image generator: built-in procedural art, or a local AUTOMATIC1111/Forge server")
    ap.add_argument("--a1111-url", default="http://127.0.0.1:7860", help="AUTOMATIC1111/Forge address (started with --api)")
    ap.add_argument("--imagine-size", default="1024x576", help="generated image size")
    ap.add_argument("--imagine-steps", type=int, default=4, help="sampling steps (4 suits SDXL-Turbo)")
    ap.add_argument("--imagine-model", default="claude-opus-5-5", help="Claude model for the optional extrapolate step")
    ap.add_argument("--live-backend", default="auto", choices=["auto", "local", "remote", "fal", "a1111", "filter", "off"],
                    help="live mode keyframes: local (free, this computer's processor via OpenVINO), fal (cloud, paid, needs"
                         " FAL_KEY), a1111 (a GPU machine), filter (offline test, not AI); auto = local when OpenVINO is installed")
    ap.add_argument("--local-model", default="sdxs", help="local model: sdxs (fastest), sd-turbo, or a folder")
    ap.add_argument("--local-vae", default="taesd", help="taesd (tiny and fast, default) or full (the model's own, slower)")
    ap.add_argument("--local-device", default="CPU", help="OpenVINO device: CPU, GPU (Intel graphics) or AUTO")
    ap.add_argument("--fal-model", default="fal-ai/fast-lcm-diffusion/image-to-image", help="fal image-to-image model")
    ap.add_argument("--reference", default="feedback",
                    help="live reference: feedback (evolve the last picture), camera:0, a path to an image or video, or push"
                         " (a phone camera from the sandbox page)")
    ap.add_argument("--live-size", default="576x320", help="keyframe size (local models round to multiples of 64)")
    ap.add_argument("--melt-size", default="960x540", help="melt working size (CPU cost grows with it)")
    ap.add_argument("--live-steps", type=int, default=4, help="sampling steps per keyframe")
    ap.add_argument("--engine", default="auto", choices=["auto", "openvino", "coreml", "torch"],
                    help="local AI engine: coreml (Apple Neural Engine), openvino (Intel), torch (NVIDIA / Apple GPU)")
    ap.add_argument("--compute", default="ne", choices=["ne", "gpu", "all"],
                    help="Core ML: ne = Neural Engine (leaves the GPU to Resolume), gpu, all")
    ap.add_argument("--profile", default="balanced", choices=["show", "balanced", "max", "off"],
                    help="resource manager: show = Resolume/Lightkey first, max = AI takes all that's free, off")
    ap.add_argument("--ai-process", action="store_true",
                    help="run the local AI in its own low-priority process (the show apps get the CPU first)")
    ap.add_argument("--ai-process-port", type=int, default=8776)
    ap.add_argument("--worker-url", default="", help="AI worker on another machine, e.g. https://studio-mac.local:8775")
    ap.add_argument("--worker-fingerprint", default="", help="the worker's certificate fingerprint (it prints it)")
    ap.add_argument("--no-fallback", action="store_true", help="don't fall back to the local AI when the worker is down")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
