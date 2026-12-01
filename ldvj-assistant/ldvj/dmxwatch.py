"""Watching the lights: Lightkey's DMX output over sACN (E1.31), to confirm a cue did something.

In Lightkey, add an sACN output (DMX output settings) next to your USB interface. The
assistant listens on UDP 5568 (multicast 239.255.<universe>), keeps the latest 512 channels
per universe, and can tell when the rig changed.
"""
from __future__ import annotations

import socket
import struct
import threading
import time

SACN_PORT = 5568
ACN_ID = b"ASC-E1.17\x00\x00\x00"


def parse_sacn(data: bytes) -> tuple[int, bytes] | None:
    """(universe, 512 channel levels) from an E1.31 data packet, or None."""
    if len(data) < 126 or data[4:16] != ACN_ID:
        return None
    universe = struct.unpack(">H", data[113:115])[0]
    if data[125] != 0:              # start code 0 = dimmer data
        return None
    levels = data[126:126 + 512]
    return universe, bytes(levels).ljust(512, b"\x00")


def make_sacn(universe: int, levels: bytes, seq: int = 0) -> bytes:
    """An E1.31 data packet (for tests and for sending levels)."""
    levels = bytes(levels[:512]).ljust(512, b"\x00")
    root = struct.pack(">HH", 0x0010, 0x0000) + ACN_ID + struct.pack(">H", 0x7000 | (110 + 512)) + \
        struct.pack(">I", 0x00000004) + b"\x11" * 16
    frame = struct.pack(">H", 0x7000 | (88 + 512)) + struct.pack(">I", 0x00000002) + \
        b"LDVJ".ljust(64, b"\x00") + bytes([100]) + struct.pack(">H", 0) + bytes([seq & 255, 0]) + \
        struct.pack(">H", universe)
    dmp = struct.pack(">H", 0x7000 | (11 + 512)) + bytes([0x02, 0xA1]) + struct.pack(">HHH", 0, 1, 513) + \
        b"\x00" + levels
    return root + frame + dmp


class SACNMonitor:
    def __init__(self, universes=(1, 2, 3, 4), port: int = SACN_PORT, bind: str = ""):
        self.levels: dict[int, bytes] = {}
        self.last_packet = 0.0
        self.status = "off"
        self.running = True
        self.sock = None
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            s.bind((bind, port))
            for u in universes:
                group = socket.inet_aton(f"239.255.{u >> 8}.{u & 255}")
                try:
                    s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, group + socket.inet_aton("0.0.0.0"))
                except OSError:
                    pass            # unicast still works
            s.settimeout(0.5)
            self.sock = s
            self.status = f"listening for sACN on UDP {port}"
            threading.Thread(target=self._run, daemon=True).start()
        except OSError as e:
            self.status = f"unavailable ({e})"

    def _run(self) -> None:
        while self.running:
            try:
                data, _ = self.sock.recvfrom(1024)
            except TimeoutError:
                continue
            except OSError:
                break
            p = parse_sacn(data)
            if p:
                self.levels[p[0]] = p[1]
                self.last_packet = time.monotonic()

    @property
    def live(self) -> bool:
        return time.monotonic() - self.last_packet < 2.0

    def snapshot(self) -> dict[int, bytes]:
        return dict(self.levels)

    @staticmethod
    def diff(a: dict[int, bytes], b: dict[int, bytes], threshold: int = 8) -> int:
        """How many channels moved by more than `threshold` (0-255) between two snapshots."""
        n = 0
        for u in set(a) | set(b):
            x, y = a.get(u, bytes(512)), b.get(u, bytes(512))
            n += sum(1 for i in range(512) if abs(x[i] - y[i]) > threshold)
        return n

    def close(self) -> None:
        self.running = False
        if self.sock:
            self.sock.close()
