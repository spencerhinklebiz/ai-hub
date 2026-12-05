"""python -m lyricviz  — start the bridge."""
from __future__ import annotations

import argparse
import asyncio
import logging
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

    if scene is not None:
        from .ndi import NDIOutput
        ndi = NDIOutput(scene, name=args.ndi_name, fps=args.fps)
        if ndi.start():
            log.info("NDI source '%s' is live at %s, %d fps (%s background)", args.ndi_name, args.size, args.fps, args.ndi_background)
        else:
            log.warning("%s", ndi.error)
            log.warning("Install the NDI runtime (ndi.video/tools) or run with --no-ndi")

    ears = None
    if not args.no_listen:
        try:
            from . import hear as _h
            if not _h.has_parakeet():
                import faster_whisper  # noqa: F401  (one of the two is needed; mlx-whisper is optional on Apple Silicon)
            from .ears import Ears
            library = None
            if not args.no_tracks:
                from . import hear
                from .prep import Library
                loop = asyncio.get_running_loop()
                prep_model = args.prep_model
                if prep_model == "auto":  # (Parakeet, the default engine, has one size and ignores this)
                    prep_model = "turbo" if (args.engine not in ("faster", "parakeet") and hear.apple_silicon()) else "small"
                def shared_engine():  # Parakeet is one model for both jobs: use the one already loaded for listening
                    e = getattr(hub, "ears", None) and hub.ears.engine
                    return e if isinstance(e, hear.Parakeet) else None

                library = Library(Path(args.tracks_dir) if args.tracks_dir else None,
                                  engine_loader=lambda: shared_engine() or hear.load_engine(args.engine, prep_model, args.language),
                                  on_change=lambda item: loop.call_soon_threadsafe(
                                      lambda: asyncio.ensure_future(hub.broadcast({"type": "track", "track": item}, hub.controls))))
                hub.library = library
                for d in library.items.values():  # finish anything left half-done last time
                    if d.get("status") in ("queued", "working"):
                        library.queue(d["id"])
            ears = Ears(hub, engine=args.engine, model=args.model, device=args.input, file=args.listen_file,
                        step=args.step, language=args.language, library=library, lead=args.lead)
            await ears.begin(listen=args.listen or bool(args.listen_file))
        except ImportError as e:
            log.warning("Listening is off: speech recognition isn't installed (%s). Run: pip install -r requirements.txt", e)

    def status():
        return {"listening": bool(ears and ears.listener), **({"hearing": ears.state} if ears else {}),"ndi": bool(ndi and ndi.running), "ndi_error": ndi.error if ndi else "off",
                "controls": len(hub.controls), "outputs": len(hub.outputs),
                "plugins": [f"{h}:{p}" for h, p in (osc.targets if osc else {})]}

    app = build_app(hub, status, scene)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, args.host, args.port).start()
    ip = lan_ip()
    print(f"\nLyric Visualizer {__version__}")
    print(f"  Control page (this computer): http://localhost:{args.port}")
    ssl_ctx = None if args.no_https else make_cert(Path.home() / ".lyricviz")
    if ssl_ctx:
        await web.TCPSite(runner, args.host, args.port + 1, ssl_context=ssl_ctx).start()
        print(f"  Optional phone control (Wi-Fi): https://{ip}:{args.port + 1}   (accept the certificate warning once)")
    else:
        print(f"  Optional phone control (Wi-Fi): http://{ip}:{args.port}   (phone microphone features need HTTPS)")
    print(f"  Browser output window: http://localhost:{args.port}/?output")
    if osc:
        await start_osc_in(hub, port=args.osc_in)
        print(f"  OSC: lyrics to plugin on UDP {', '.join(f'{h}:{p}' for h, p in osc.targets)}; commands in on UDP {args.osc_in}")
    print(f"  Fonts folder (shared with the Resolume plugin): {font_dir}")
    if ears:
        src = args.listen_file or args.input or "the default input (microphone)"
        print(f"  Listening for lyrics: {'ON' if ears.state['on'] else 'off (turn on in the control page)'} · input: {src}")
        if ears.library is not None:
            n = sum(1 for d in ears.library.items.values() if d.get("status") == "ready")
            print(f"  Prepared tracks: {n} (add the DJ's tracks in the control page) · folder: {ears.library.dir}")
    print()
    try:
        await asyncio.Event().wait()
    finally:
        if ears:
            await ears.close()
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
    g = ap.add_argument_group("listening (hear the song and put the sung words up live)")
    g.add_argument("--listen", action="store_true", help="start listening straight away")
    g.add_argument("--no-listen", action="store_true", help="don't load speech recognition at all")
    g.add_argument("--input", help="audio input: name (or part of it) or number; default: the system input. See --list-inputs")
    g.add_argument("--list-inputs", action="store_true", help="list audio inputs and exit")
    g.add_argument("--model", default="auto", choices=["auto", "tiny", "base", "small", "medium", "turbo"],
                   help="Whisper size: bigger is more accurate but slower (auto: small on Apple Silicon, base elsewhere)")
    g.add_argument("--engine", default="auto", choices=["auto", "parakeet", "whisper", "faster", "mlx"],
                   help="auto: Parakeet if installed (most accurate on singing, ~1 s behind); whisper: mlx-whisper on "
                        "Apple Silicon, else faster-whisper")
    g.add_argument("--step", type=float, help="seconds between passes (auto: 0.5 for Parakeet and the Apple GPU, 1.0 for Whisper on CPU)")
    g.add_argument("--language", default="en", help="language sung, e.g. en, es, de (default en)")
    g.add_argument("--lead", type=float, default=0.12,
                   help="prepared tracks: show each word this many seconds early, to make up for NDI/Resolume (default 0.12)")
    g.add_argument("--tracks-dir", help="prepared tracks folder (default ~/Documents/Lyric Visualizer/Tracks)")
    g.add_argument("--prep-model", default="auto", choices=["auto", "tiny", "base", "small", "medium", "turbo"],
                   help="speech model for preparing tracks (auto: turbo on Apple Silicon, small elsewhere)")
    g.add_argument("--no-tracks", action="store_true", help="don't use prepared tracks")
    g.add_argument("--listen-file", help="test: play an audio file into the listener in real time instead of a microphone")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    if args.list_inputs:
        from .hear import list_inputs
        for d in list_inputs():
            print(f"{d['index']:3d}  {d['name']}  ({d['channels']} ch)")
        return
    if not args.plugin:
        args.plugin = ["127.0.0.1:7400"]
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "huggingface_hub", "faster_whisper"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
