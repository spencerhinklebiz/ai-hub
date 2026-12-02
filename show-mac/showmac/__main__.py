"""python -m showmac            dashboard at http://localhost:8780 (add --show to start in show mode)
python -m showmac release    put back anything a crashed run left paused or slowed
sudo python -m showmac       also pauses Spotlight indexing and Time Machine during the show
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import webbrowser

from aiohttp import web

from . import __version__
from .manager import Manager
from .web import build_app

log = logging.getLogger("showmac")


async def serve(mgr: Manager, port: int, open_browser: bool):
    runner = web.AppRunner(build_app(mgr, port), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    url = f"http://localhost:{port}"
    print(f"Show Mac {__version__}: {url}   (Ctrl+C puts everything back and quits)", flush=True)
    if open_browser:
        webbrowser.open(url)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):
            pass

    async def ticker():
        while True:
            try:
                await mgr.tick()
            except Exception:
                log.exception("tick")
            await asyncio.sleep(mgr.interval)

    task = loop.create_task(ticker())
    try:
        await stop.wait()
    finally:
        task.cancel()
        mgr.release_all()
        await runner.cleanup()
        print("Show Mac stopped; everything is back as it was.", flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="showmac", description="Resource manager for a show Mac")
    ap.add_argument("command", nargs="?", default="run", choices=["run", "release"])
    ap.add_argument("--port", type=int, default=8780)
    ap.add_argument("--show", action="store_true", help="start in show mode")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    mgr = Manager()
    n = mgr.recover()
    if args.command == "release":
        print(f"Put back {n} processes." if n else "Nothing was left changed.")
        return
    if args.show:
        mgr.snapshot = mgr.sample()
        mgr.set_show(True)
    asyncio.run(serve(mgr, args.port, not args.no_browser))


if __name__ == "__main__":
    main()
