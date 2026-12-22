"""Minimal OSC 1.0 encode/decode (no dependency)."""
from __future__ import annotations

import struct


def _pad(b: bytes) -> bytes:
    return b + b"\0" * (4 - len(b) % 4)


def encode(address: str, *args) -> bytes:
    tags = ","
    data = b""
    for a in args:
        if isinstance(a, bool):
            tags += "T" if a else "F"
        elif isinstance(a, int):
            tags += "i"
            data += struct.pack(">i", a)
        elif isinstance(a, float):
            tags += "f"
            data += struct.pack(">f", a)
        else:
            tags += "s"
            data += _pad(str(a).encode())
    return _pad(address.encode()) + _pad(tags.encode()) + data


def _read_str(data: bytes, i: int) -> tuple[str, int]:
    end = data.index(b"\0", i)
    s = data[i:end].decode(errors="replace")
    i = end + 1
    i += (4 - i % 4) % 4
    return s, i


def decode(data: bytes) -> list[tuple[str, list]]:
    """Returns a list of (address, args); bundles are flattened."""
    if data.startswith(b"#bundle"):
        out = []
        i = 16
        while i + 4 <= len(data):
            (size,) = struct.unpack(">i", data[i:i + 4])
            out += decode(data[i + 4:i + 4 + size])
            i += 4 + size
        return out
    addr, i = _read_str(data, 0)
    if i >= len(data):
        return [(addr, [])]
    tags, i = _read_str(data, i)
    args = []
    for t in tags[1:]:
        if t == "i":
            args.append(struct.unpack(">i", data[i:i + 4])[0])
            i += 4
        elif t == "f":
            args.append(struct.unpack(">f", data[i:i + 4])[0])
            i += 4
        elif t == "s":
            s, i = _read_str(data, i)
            args.append(s)
        elif t == "T":
            args.append(True)
        elif t == "F":
            args.append(False)
        elif t == "d":
            args.append(struct.unpack(">d", data[i:i + 8])[0])
            i += 8
        elif t == "h":
            args.append(struct.unpack(">q", data[i:i + 8])[0])
            i += 8
    return [(addr, args)]
