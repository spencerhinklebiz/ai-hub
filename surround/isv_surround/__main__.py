"""Command line:

  python -m isv_surround                 run with the audio interface
  python -m isv_surround --demo          run with a built-in test track (no hardware)
  python -m isv_surround --devices       list audio devices
  python -m isv_surround --render in.wav out.wav [--seconds 60] [--fx orbit,upmix]
                                          process a stereo file to an 8-channel WAV
"""
from __future__ import annotations

import argparse
import asyncio
import socket
import sys
import threading
import time

import numpy as np

from . import __version__, config
from .engine import Engine


def local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def run_demo_audio(engine: Engine, stop: threading.Event) -> None:
    from .demo import DemoTrack
    demo = DemoTrack(engine.sr, n_in=engine.n_in)
    period = engine.block / engine.sr
    nxt = time.perf_counter()
    while not stop.is_set():
        engine.process(demo.block(engine.block))
        nxt += period
        delay = nxt - time.perf_counter()
        if delay > 0:
            time.sleep(delay)
        else:
            nxt = time.perf_counter()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="isv_surround", description="ISV Surround processor")
    ap.add_argument("--demo", action="store_true", help="run with a built-in test track, no audio hardware")
    ap.add_argument("--devices", action="store_true", help="list audio devices and exit")
    ap.add_argument("--device", default=None, help="audio device name or number (default: first with 8 in and 8 out)")
    ap.add_argument("--rate", type=int, default=48000)
    ap.add_argument("--block", type=int, default=512, help="audio block size (multiple of 512)")
    ap.add_argument("--http", type=int, default=8080)
    ap.add_argument("--ws", type=int, default=8765)
    ap.add_argument("--render", nargs=2, metavar=("IN_WAV", "OUT_WAV"))
    ap.add_argument("--seconds", type=float, default=None)
    ap.add_argument("--fx", default="", help="with --render: effects to switch on, comma separated")
    ap.add_argument("--send", type=float, default=0.5, help="with --render: how much of the track to treat as FX send")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)

    layout = config.load_layout()
    settings = config.load_settings()

    if a.render:
        from .render import load_stereo, render, write_wav
        eng = Engine(layout, a.rate, a.block, settings=settings)
        for name in filter(None, a.fx.split(",")):
            eng.set_param(f"{name.strip()}.on", True)
        stereo = None if a.render[0] == "demo" else load_stereo(a.render[0], a.rate)
        out = render(eng, stereo, a.seconds or (30 if stereo is None else None), a.send)
        write_wav(a.render[1], out, a.rate)
        print(f"Wrote {a.render[1]}: {out.shape[1]} channels, {out.shape[0] / a.rate:.1f} s")
        for s in layout["speakers"]:
            print(f"  channel {s['out']}: {s['name']}")
        return 0

    if a.devices:
        from .audio_io import list_devices
        print(list_devices())
        return 0

    from .server import ControlServer
    eng = Engine(layout, a.rate, a.block, settings=settings)
    stop = threading.Event()
    audio_info = {"mode": "demo" if a.demo else "interface"}
    stream = None
    if a.demo:
        threading.Thread(target=run_demo_audio, args=(eng, stop), daemon=True).start()
    else:
        from .audio_io import open_stream
        try:
            stream, info = open_stream(eng, a.device, a.rate, a.block)
            audio_info.update(info)
        except Exception as e:
            print(f"Could not open the audio interface: {e}\nTry --devices to see what is connected, or --demo.")
            return 1
    srv = ControlServer(eng, settings, a.http, a.ws, audio_info)
    ip = local_ip()
    print(f"ISV Surround {__version__}  ({'demo track' if a.demo else audio_info.get('device', '')})")
    print(f"  Control page on this computer:  http://localhost:{a.http}")
    print(f"  From a phone on the same Wi-Fi: http://{ip}:{a.http}")
    print(f"  OSC in: port {settings['lightsync']['osc_listen_port']}.  Stop with Ctrl+C.")
    try:
        asyncio.run(srv.main())
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        if stream is not None:
            stream.stop()
            stream.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
