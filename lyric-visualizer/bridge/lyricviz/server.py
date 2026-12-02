"""Web server: serves the app to phones on the Wi-Fi (HTTP and HTTPS) and runs the WebSocket hub."""
from __future__ import annotations

import json
import logging
import shutil
import socket
import ssl
import subprocess
from pathlib import Path

from aiohttp import WSMsgType, web

from . import __version__
from .fonts import WEB

log = logging.getLogger("lyricviz")


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def make_cert(folder: Path) -> ssl.SSLContext | None:
    """Self-signed certificate so phones allow the microphone (browsers need HTTPS for it)."""
    folder.mkdir(parents=True, exist_ok=True)
    crt, key = folder / "bridge.crt", folder / "bridge.key"
    if not (crt.exists() and key.exists()):
        openssl = shutil.which("openssl")
        if not openssl:
            log.warning("openssl not found: HTTPS is off, so phones can't use their microphone through the bridge")
            return None
        ip = lan_ip()
        host = socket.gethostname()
        san = f"subjectAltName=DNS:localhost,DNS:{host},DNS:{host}.local,IP:127.0.0.1,IP:{ip}"
        r = subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "825",
                            "-keyout", str(key), "-out", str(crt), "-subj", "/CN=Lyric Visualizer bridge", "-addext", san],
                           capture_output=True, text=True)
        if r.returncode != 0:
            log.warning("couldn't make an HTTPS certificate: %s", r.stderr.strip()[:200])
            return None
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(str(crt), str(key))
    return ctx


def build_app(hub, status=lambda: {}, scene=None) -> web.Application:
    app = web.Application(client_max_size=32 * 1024 * 1024)

    async def ws_handler(request):
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=32 * 1024 * 1024)
        await ws.prepare(request)
        role = "control"
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    m = json.loads(msg.data)
                except ValueError:
                    continue
                if m.get("type") == "hello":
                    role = "output" if m.get("role") == "output" else "control"
                    await hub.join(ws, role)
                    log.info("%s connected from %s", role, request.remote)
                elif role == "control":
                    await hub.from_control(m)
        finally:
            hub.leave(ws)
        return ws

    async def info(request):
        return web.json_response({"app": "lyricviz-bridge", "version": __version__, **status()})

    async def index(request):
        return web.FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    async def frame(request):
        # What the NDI output is showing right now (a check when there's no NDI viewer handy).
        if scene is None:
            raise web.HTTPNotFound(text="NDI output is off")
        import skia
        arr = scene.render()
        img = skia.Image.fromarray(arr, colorType=skia.kBGRA_8888_ColorType, alphaType=skia.kUnpremul_AlphaType)
        return web.Response(body=bytes(img.encodeToData()), content_type="image/png", headers={"Cache-Control": "no-store"})

    async def imagine_image(request):
        im = hub.imaginer
        try:
            data, ctype = im.images[int(request.match_info["id"])]
        except (AttributeError, KeyError, ValueError):
            raise web.HTTPNotFound()
        return web.Response(body=data, content_type=ctype, headers={"Cache-Control": "max-age=3600"})

    async def sandbox(request):
        page = WEB / "sandbox" / "index.html"
        if not page.exists():
            raise web.HTTPNotFound(text="The room-imagery sandbox page isn't built yet")
        return web.FileResponse(page, headers={"Cache-Control": "no-cache"})

    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/api/imagine/image/{id}", imagine_image)
    app.router.add_get("/sandbox", sandbox)
    app.router.add_get("/sandbox/", sandbox)
    app.router.add_get("/api/frame.png", frame)
    app.router.add_get("/api/info", info)
    app.router.add_get("/", index)
    app.router.add_static("/", WEB, show_index=False)
    return app
