"""python -m lyricviz  — start the bridge."""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
from pathlib import Path

from aiohttp import web

from . import __version__
from .fonts import BUNDLED, FontBook, sync_shared
from .hub import Hub
from .osc import OSCOut, start_osc_in
from .server import build_app, lan_ip, make_cert

log = logging.getLogger("lyricviz")


def parse_target(s: str):
    host, _, port = s.rpartition(":")
    return (host or "127.0.0.1", int(port))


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
    if kind == "auto":  # free first: the local model if OpenVINO is installed
        try:
            import openvino  # noqa: F401
            import transformers  # noqa: F401
            kind = "local"
        except ImportError:
            kind = "fal" if os.environ.get("FAL_KEY") else "filter"
    if kind == "local":
        from .localgen import LocalBackend
        lw, lh = lw // 64 * 64, lh // 64 * 64
        backend = LocalBackend(args.local_model, lw, lh, device=args.local_device, vae=args.local_vae)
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


async def run(args):
    font_dir = sync_shared(Path(args.fonts_dir) if args.fonts_dir else None)
    scene = ndi = None
    fontbook = None
    try:
        from .render import Scene, family_of
        fontbook = FontBook([BUNDLED, font_dir], family_of=family_of)
        if not args.no_ndi:
            w, h = (int(x) for x in args.size.lower().split("x"))
            scene = Scene(w, h, fontbook, background=args.ndi_background)
    except ImportError as e:
        log.warning("Skia isn't installed (%s): NDI output is off", e)
        fontbook = FontBook([BUNDLED, font_dir])

    osc = None if args.no_osc else OSCOut([parse_target(t) for t in args.plugin])
    hub = Hub(scene=scene, osc=osc, fontbook=fontbook, font_dir=font_dir)
    imaginer = None
    if not args.no_imagine:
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

    def status():
        return {"ndi": bool(ndi and ndi.running), "ndi_error": ndi.error if ndi else "off",
                "controls": len(hub.controls), "outputs": len(hub.outputs),
                "plugins": [f"{h}:{p}" for h, p in (osc.targets if osc else {})]}

    app = build_app(hub, status, scene)
    if imaginer:
        imaginer.start()
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, args.host, args.port).start()
    ip = lan_ip()
    print(f"\nLyric Visualizer bridge {__version__}")
    print(f"  On this computer:      http://localhost:{args.port}")
    ssl_ctx = None if args.no_https else make_cert(Path.home() / ".lyricviz")
    if ssl_ctx:
        await web.TCPSite(runner, args.host, args.port + 1, ssl_context=ssl_ctx).start()
        print(f"  On your phone (Wi-Fi): https://{ip}:{args.port + 1}   (accept the certificate warning once)")
    else:
        print(f"  On your phone (Wi-Fi): http://{ip}:{args.port}   (microphone features need HTTPS)")
    print(f"  Browser output window: http://localhost:{args.port}/?output")
    if imaginer:
        print(f"  Sandbox, room to images: {'https' if ssl_ctx else 'http'}://{ip}:{args.port + (1 if ssl_ctx else 0)}/sandbox/"
              f"   (image generator: {imaginer.backend.name})")
        if imaginer.live is not None:
            lv = imaginer.live
            print(f"  Live mode: {lv.backend.name}{'' if getattr(lv.backend, 'ai', True) else ' (TEST FILTER, not AI)'},"
                  f" reference {lv.ref.spec}; watch at http://localhost:{args.port}/api/imagine/live.mjpg")
    if osc:
        await start_osc_in(hub, port=args.osc_in)
        print(f"  OSC: lyrics to plugin on UDP {', '.join(f'{h}:{p}' for h, p in osc.targets)}; commands in on UDP {args.osc_in}")
    print(f"  Fonts folder (shared with the Resolume plugin): {font_dir}\n")
    try:
        await asyncio.Event().wait()
    finally:
        if imaginer:
            await imaginer.stop()
        if ndi:
            ndi.stop()
        await runner.cleanup()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="lyricviz", description="Lyric Visualizer bridge: phone app -> NDI and the Resolume plugin")
    ap.add_argument("--host", default="0.0.0.0", help="address to listen on (default: all, so phones can connect)")
    ap.add_argument("--port", type=int, default=8770, help="HTTP port; HTTPS uses the next one (default 8770/8771)")
    ap.add_argument("--no-https", action="store_true")
    ap.add_argument("--size", default="1920x1080", help="NDI resolution, e.g. 1920x1080 or 3840x2160")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--ndi-name", default="Lyric Visualizer")
    ap.add_argument("--ndi-background", default="transparent", choices=["transparent", "black", "green", "follow"],
                    help="NDI background; 'follow' uses the app's setting (default transparent)")
    ap.add_argument("--no-ndi", action="store_true")
    ap.add_argument("--plugin", action="append", default=[], metavar="HOST:PORT",
                    help="where the Resolume plugin listens (default 127.0.0.1:7400; plugins also announce themselves)")
    ap.add_argument("--osc-in", type=int, default=7401, help="UDP port for commands from Resolume / the plugin")
    ap.add_argument("--no-osc", action="store_true")
    ap.add_argument("--fonts-dir", help="shared fonts folder (default ~/Documents/Lyric Visualizer/Fonts)")
    ap.add_argument("--no-imagine", action="store_true", help="turn off the conversation-imagery sandbox (/sandbox)")
    ap.add_argument("--imagine-backend", default="procedural", choices=["procedural", "a1111"],
                    help="sandbox image generator: built-in procedural art, or a local AUTOMATIC1111/Forge server")
    ap.add_argument("--a1111-url", default="http://127.0.0.1:7860", help="AUTOMATIC1111/Forge address (started with --api)")
    ap.add_argument("--imagine-size", default="1024x576", help="generated image size")
    ap.add_argument("--imagine-steps", type=int, default=4, help="sampling steps (4 suits SDXL-Turbo)")
    ap.add_argument("--imagine-model", default="claude-opus-5-5", help="Claude model for the optional extrapolate step")
    ap.add_argument("--live-backend", default="auto", choices=["auto", "local", "fal", "a1111", "filter", "off"],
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
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    if not args.plugin:
        args.plugin = ["127.0.0.1:7400"]
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
