import asyncio
import base64
import json
import os
import socket
import struct
import threading
import time

from isv_surround import config
from isv_surround.engine import Engine
from isv_surround.server import ControlServer


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Client:
    def __init__(self, port):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=3)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET / HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.s.recv(1)
        assert b"101" in buf.split(b"\r\n")[0]

    def _exact(self, n):
        b = b""
        while len(b) < n:
            b += self.s.recv(n - len(b))
        return b

    def recv(self):
        h = self._exact(2)
        ln = h[1] & 0x7F
        if ln == 126:
            ln = struct.unpack("!H", self._exact(2))[0]
        elif ln == 127:
            ln = struct.unpack("!Q", self._exact(8))[0]
        return json.loads(self._exact(ln))

    def send(self, obj):
        data = json.dumps(obj).encode()
        mask = os.urandom(4)
        hdr = bytes([0x81, 0x80 | 126]) + struct.pack("!H", len(data)) if len(data) >= 126 else bytes([0x81, 0x80 | len(data)])
        self.s.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def wait(self, t, timeout=3):
        end = time.time() + timeout
        while time.time() < end:
            m = self.recv()
            if m["t"] == t:
                return m
        raise TimeoutError(t)


def test_websocket_hello_set_and_layout():
    eng = Engine(config.DEFAULT_LAYOUT, settings={"tempo": {"source": "manual"}})
    eng.set_param("chase.on", True)  # chase events carry speaker indexes (regression: numpy ints broke the JSON)
    settings = config.load_settings()
    settings["lightsync"]["osc_listen_port"] = free_port()
    settings["lightsync"]["midi_out"] = ""
    http, ws = free_port(), free_port()
    srv = ControlServer(eng, settings, http, ws)
    stop = threading.Event()

    def audio():
        import numpy as np
        while not stop.is_set():
            eng.process(np.full((512, 8), 0.05, np.float32))
            time.sleep(0.01)

    threading.Thread(target=audio, daemon=True).start()
    threading.Thread(target=lambda: asyncio.run(srv.main()), daemon=True).start()
    time.sleep(0.5)
    c = Client(ws)
    hello = c.recv()
    assert hello["t"] == "hello" and "orbit" in hello["schema"]
    c.send({"t": "set", "k": "orbit.feedback", "v": 0.77})
    p = c.wait("params")
    assert abs(p["params"]["orbit.feedback"] - 0.77) < 1e-9
    lay = hello["layout"]
    lay["speakers"][3]["pos"][1] = -9.0
    c.send({"t": "layout", "layout": lay})
    m = c.wait("layout")
    assert m["layout"]["speakers"][3]["pos"][1] == -9.0
    c.send({"t": "lfmap", "freq": 63})
    m = c.wait("lfmap")
    assert len(m["grid"]) == len(m["ys"])
    chase_seen = False
    for _ in range(40):
        tick = c.wait("tick")
        chase_seen = chase_seen or any(e["type"] == "chase" for e in tick["events"])
    assert "bpm" in tick["status"] and chase_seen
    assert not [l for l in srv.log_lines if "update problem" in l]
    # the page itself is served
    import urllib.request
    html = urllib.request.urlopen(f"http://127.0.0.1:{http}/").read().decode()
    assert "ISV Surround" in html
    stop.set()
