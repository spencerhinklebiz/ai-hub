"""Control server: serves the web page (HTTP) and talks to it over a
WebSocket (both stdlib, no extra packages). Also runs the event dispatcher
that feeds light sync with low delay."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import struct
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from . import config
from .lightsync import LightSync
from .rig import lf_map

WEB = Path(__file__).parent / "web"
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def _jsonable(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (set, tuple)):
        return list(o)
    return str(o)


class WSClient:
    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer
        self.alive = True

    async def send(self, obj) -> None:
        data = json.dumps(obj, separators=(",", ":"), default=_jsonable).encode()
        n = len(data)
        if n < 126:
            hdr = struct.pack("!BB", 0x81, n)
        elif n < 65536:
            hdr = struct.pack("!BBH", 0x81, 126, n)
        else:
            hdr = struct.pack("!BBQ", 0x81, 127, n)
        try:
            self.writer.write(hdr + data)
            await self.writer.drain()
        except (ConnectionError, RuntimeError):
            self.alive = False

    async def recv(self):
        """Returns a text message, or None when the connection closes."""
        buf = b""
        while True:
            h = await self.reader.readexactly(2)
            fin, op = h[0] & 0x80, h[0] & 0x0F
            masked, ln = h[1] & 0x80, h[1] & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", await self.reader.readexactly(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", await self.reader.readexactly(8))[0]
            mask = await self.reader.readexactly(4) if masked else b"\0\0\0\0"
            payload = bytearray(await self.reader.readexactly(ln))
            for i in range(ln):
                payload[i] ^= mask[i % 4]
            if op == 0x8:
                return None
            if op == 0x9:  # ping -> pong
                self.writer.write(struct.pack("!BB", 0x8A, len(payload)) + bytes(payload))
                continue
            if op in (0x1, 0x0, 0x2):
                buf += bytes(payload)
                if fin:
                    return buf.decode(errors="replace")


async def ws_handshake(reader, writer) -> WSClient | None:
    req = b""
    while b"\r\n\r\n" not in req:
        chunk = await reader.read(4096)
        if not chunk:
            return None
        req += chunk
    headers = {}
    for line in req.decode(errors="replace").split("\r\n")[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    key = headers.get("sec-websocket-key")
    if not key:
        writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
        return None
    accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
    writer.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
    await writer.drain()
    return WSClient(reader, writer)


class ControlServer:
    def __init__(self, engine, settings: dict, http_port: int = 8080, ws_port: int = 8765, audio_info: dict | None = None):
        self.engine = engine
        self.settings = settings
        self.http_port, self.ws_port = http_port, ws_port
        self.clients: set[WSClient] = set()
        self.ui_events: list = []
        self.log_lines: list = []
        self.audio_info = audio_info or {}
        self.light = LightSync(settings["lightsync"], engine.command, self.log)
        self._save_at = 0.0
        self.loop = None

    def log(self, msg: str) -> None:
        self.log_lines = (self.log_lines + [time.strftime("%H:%M:%S ") + msg])[-50:]

    # -- event dispatcher (thread): light sync gets events as soon as they exist
    def _dispatch(self) -> None:
        import queue as q
        while True:
            try:
                ev = self.engine.events.get(timeout=0.05)
            except q.Empty:
                self.light.flush_notes()
                continue
            self.light.handle_event(ev)
            self.ui_events.append(ev)
            if ev.get("type") == "error":
                self.log(ev.get("msg", "error"))
            if len(self.ui_events) > 200:
                self.ui_events = self.ui_events[-100:]

    def hello(self) -> dict:
        return {"t": "hello", "schema": self.engine.schema(), "params": self.engine.get_params(),
                "layout": self.engine.layout, "alignment": self.engine.alignment, "settings": self.settings,
                "status": self.engine.status(), "audio": self.audio_info, "light": self.light.status}

    async def handle(self, client: WSClient, msg: dict) -> None:
        t = msg.get("t")
        eng = self.engine
        if t in ("set", "trigger", "toggle", "bpm", "tap", "downbeat", "tempo_source", "fake_drop", "align_start"):
            eng.command(msg)
            if t in ("set", "toggle"):
                self._save_at = time.time() + 1.0
            if t == "tempo_source":
                self.settings["tempo"]["source"] = msg["v"]
                self._save_at = time.time() + 1.0
            await asyncio.sleep(0.03)
            await self.broadcast({"t": "params", "params": eng.get_params()})
        elif t == "layout":
            lay = config.validate_layout(msg["layout"])
            eng.command({"t": "layout", "layout": lay})
            config.save_layout(lay)
            await asyncio.sleep(0.05)
            await self.broadcast({"t": "layout", "layout": eng.layout, "alignment": eng.alignment})
        elif t == "lfmap":
            lay = config.validate_layout(msg.get("layout") or eng.layout)
            xs, ys, grid, rep = lf_map(lay, float(msg.get("freq", 63)), 0.5)
            await client.send({"t": "lfmap", "xs": xs.round(2).tolist(), "ys": ys.round(2).tolist(),
                               "grid": np.round(grid, 1).tolist(), "report": rep})
        elif t == "align_apply":
            res = eng.align_result
            if res:
                lay = dict(eng.layout)
                lay["speakers"] = [dict(s, **{k: res["suggested"][s["id"]][k] for k in ("delay_trim_ms", "gain_trim_db")})
                                   if s["id"] in res["suggested"] else s for s in lay["speakers"]]
                lay = config.validate_layout(lay)
                eng.command({"t": "layout", "layout": lay})
                config.save_layout(lay)
                await asyncio.sleep(0.05)
                await self.broadcast({"t": "layout", "layout": eng.layout, "alignment": eng.alignment})
        elif t == "settings":
            for k in ("lightsync", "automation"):
                if k in msg:
                    self.settings[k].update(msg[k]) if isinstance(self.settings.get(k), dict) else None
            if "automation" in msg:
                eng.command({"t": "automation", "v": msg["automation"]})
            config.save_settings(self._settings_to_save())
            await self.broadcast({"t": "settings", "settings": self.settings})
        elif t == "light_test":
            self.light.handle_event({"type": "beat", "in_bar": 1, "beat": 0, "bpm": eng.clock.bpm})
            self.light.handle_event({"type": "drop"})
            self.log("Sent a test beat and drop to the light targets.")
        elif t == "hello":
            await client.send(self.hello())

    def _settings_to_save(self) -> dict:
        s = dict(self.settings)
        s["params"] = {k: v for k, v in self.engine.get_params().items()}
        s["tempo"] = dict(self.settings.get("tempo", {}), bpm=self.engine.clock.bpm)
        return s

    async def broadcast(self, obj) -> None:
        for c in list(self.clients):
            await c.send(obj)
            if not c.alive:
                self.clients.discard(c)

    async def ws_conn(self, reader, writer) -> None:
        client = await ws_handshake(reader, writer)
        if client is None:
            writer.close()
            return
        self.clients.add(client)
        await client.send(self.hello())
        try:
            while True:
                raw = await client.recv()
                if raw is None:
                    break
                try:
                    await self.handle(client, json.loads(raw))
                except Exception as e:  # report to the page, keep the socket
                    await client.send({"t": "error", "msg": str(e)})
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.clients.discard(client)
            writer.close()

    async def ticker(self) -> None:
        while True:
            await asyncio.sleep(0.05)
            try:
                await self._tick_once()
            except Exception as e:  # never let one bad frame stop the page updates
                self.log(f"update problem: {e}")

    async def _tick_once(self) -> None:
        eng = self.engine
        evs, self.ui_events = self.ui_events, []
        objs = list(eng.objects)
        if objs:
            self.light.send_objects(objs, eng.geom)
        st = eng.status()
        last_align = getattr(self, "_last_align", None)
        msg = {"t": "tick", "status": st, "meters": eng.meters, "events": evs[-30:],
               "objects": [[o[0], round(o[1], 2), round(o[2], 2), round(o[3], 4)] for o in objs[:40]],
               "light": {"sent": self.light.sent, "received": self.light.received, **self.light.status},
               "log": self.log_lines[-8:]}
        if st["align"] != last_align:
            self._last_align = st["align"]
            msg["align_result"] = eng.align_result
        await self.broadcast(msg)
        if self._save_at and time.time() > self._save_at:
            self._save_at = 0.0
            config.save_settings(self._settings_to_save())

    def serve_http(self) -> None:
        handler = partial(QuietHandler, directory=str(WEB))
        ThreadingHTTPServer(("0.0.0.0", self.http_port), handler).serve_forever()

    async def main(self) -> None:
        self.loop = asyncio.get_running_loop()
        threading.Thread(target=self.serve_http, daemon=True).start()
        threading.Thread(target=self._dispatch, daemon=True).start()
        self.light.start()
        srv = await asyncio.start_server(self.ws_conn, "0.0.0.0", self.ws_port)
        async with srv:
            await asyncio.gather(srv.serve_forever(), self.ticker())
