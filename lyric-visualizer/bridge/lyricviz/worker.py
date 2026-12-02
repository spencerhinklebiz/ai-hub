"""AI worker: makes the live pictures on another machine (or in a separate low-priority process).

    python -m lyricviz.worker --token SECRET                       # on the other Mac / cloud machine
    python -m lyricviz --live-backend remote --worker-url https://HOST:8775 --worker-token SECRET \\
        --worker-fingerprint AB:CD:...                              # on the show Mac

The show Mac sends a small reference picture and the prompt; the worker answers with the AI picture.
If the worker stops answering, the bridge falls back to its own local AI until it's back.

Security: a token is required whenever the worker listens beyond this machine. With --https it uses
a self-signed certificate and prints its fingerprint; give that to the bridge (--worker-fingerprint)
so it only ever talks to this worker. Prompts are short visual descriptions; nothing else is sent.

API (JSON): GET /health; POST /img2img {image (base64 JPEG or ""), prompt, strength, seed, walk} ->
image/jpeg; POST /config {size: [w, h], threads}.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import hmac
import logging
import os
import time
from pathlib import Path

from aiohttp import web

from . import __version__

log = logging.getLogger("lyricviz")


def build_worker_app(backend, token: str = "") -> web.Application:
    app = web.Application(client_max_size=16 * 1024 * 1024)
    stats = {"served": 0, "failed": 0, "ms": 0, "started": time.time()}

    @web.middleware
    async def auth(request, handler):
        if token:
            got = request.headers.get("Authorization", "")
            if not hmac.compare_digest(got.encode(), f"Bearer {token}".encode()):
                raise web.HTTPUnauthorized(text="wrong or missing worker token")
        return await handler(request)

    app.middlewares.append(auth)

    async def health(request):
        sd = getattr(backend, "sd", None)
        return web.json_response({"app": "lyricviz-worker", "version": __version__, "backend": backend.name,
                                  "ready": sd is not None, "size": list(backend.size) if hasattr(backend, "size") else None,
                                  **stats})

    async def img2img(request):
        try:
            b = await request.json()
            image = base64.b64decode(b.get("image") or "") if b.get("image") else b""
            prompt = str(b["prompt"])[:1000]
            t0 = time.monotonic()
            out = await backend.img2img(image, prompt, float(b.get("strength", 0.8)), int(b.get("seed", 0)),
                                        walk=float(b.get("walk", 0.0)))
        except (KeyError, ValueError, TypeError) as e:
            stats["failed"] += 1
            raise web.HTTPBadRequest(text=f"bad request: {e}")
        ms = int((time.monotonic() - t0) * 1000)
        stats["served"] += 1
        stats["ms"] = ms
        return web.Response(body=out, content_type="image/jpeg", headers={"X-Ms": str(ms)})

    async def config(request):
        b = await request.json()
        if "size" in b and hasattr(backend, "set_size"):
            w, h = b["size"]
            await backend.set_size(int(w), int(h), b.get("threads"))
        return web.json_response({"ok": True, "size": list(getattr(backend, "size", []))})

    app.router.add_get("/health", health)
    app.router.add_post("/img2img", img2img)
    app.router.add_post("/config", config)
    return app


def cert_fingerprint(crt: Path) -> str:
    import ssl
    der = ssl.PEM_cert_to_DER_cert(crt.read_text())
    d = hashlib.sha256(der).hexdigest().upper()
    return ":".join(d[i:i + 2] for i in range(0, len(d), 2))


def main(argv=None):
    from .localgen import LocalBackend
    from .resources import lower_priority
    ap = argparse.ArgumentParser(prog="lyricviz.worker", description="AI picture worker for the Lyric Visualizer sandbox")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8775)
    ap.add_argument("--token", default=os.environ.get("LYRICVIZ_WORKER_TOKEN", ""), help="required unless --host is 127.0.0.1")
    ap.add_argument("--https", action="store_true", help="serve HTTPS with a self-signed certificate (prints its fingerprint)")
    ap.add_argument("--engine", default="auto", help="auto, openvino, coreml, torch")
    ap.add_argument("--model", default="sdxs")
    ap.add_argument("--size", default="576x320")
    ap.add_argument("--threads", type=int, default=None)
    ap.add_argument("--compute", default="ne", help="Core ML: ne (Neural Engine), gpu, all")
    ap.add_argument("--nice", type=int, default=0, help="lower this process's priority (e.g. 10) so show apps come first")
    ap.add_argument("--with-parent", action="store_true", help="exit when the process that started this one exits")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    if args.host not in ("127.0.0.1", "localhost") and not args.token:
        ap.error("set --token (or LYRICVIZ_WORKER_TOKEN) when listening beyond this machine")
    if args.nice:
        lower_priority(args.nice)
    w, h = (int(x) for x in args.size.lower().split("x"))
    backend = LocalBackend(args.model, w, h, threads=args.threads, engine=args.engine, compute=args.compute)
    ssl_ctx = None
    if args.https:
        from .server import make_cert
        folder = Path.home() / ".lyricviz" / "worker"
        ssl_ctx = make_cert(folder)
        if ssl_ctx:
            print(f"Worker certificate fingerprint (give this to the bridge as --worker-fingerprint):\n  {cert_fingerprint(folder / 'bridge.crt')}")

    async def watch_parent():  # started by the bridge (--ai-process): never outlive it
        parent = os.getppid()
        while os.getppid() == parent:
            await asyncio.sleep(1.0)
        log.info("the bridge has stopped; AI process exiting")
        os._exit(0)

    async def run():
        app = build_worker_app(backend, args.token)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, args.host, args.port, ssl_context=ssl_ctx).start()
        print(f"AI worker {__version__} on {'https' if ssl_ctx else 'http'}://{args.host}:{args.port} — loading the model…", flush=True)
        if args.with_parent:
            asyncio.get_running_loop().create_task(watch_parent())
        await backend.warm()
        print(f"Ready: {backend.name}, {backend.size[0]}x{backend.size[1]}", flush=True)
        await asyncio.Event().wait()

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
