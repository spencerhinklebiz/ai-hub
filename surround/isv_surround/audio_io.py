"""Audio interface I/O through PortAudio (the sounddevice package)."""
from __future__ import annotations

import numpy as np


def list_devices() -> str:
    import sounddevice as sd
    return str(sd.query_devices())


def pick_device(name_or_index, n_in: int, n_out: int):
    import sounddevice as sd
    devs = sd.query_devices()
    if name_or_index is not None:
        if str(name_or_index).isdigit():
            return int(name_or_index)
        for i, d in enumerate(devs):
            if str(name_or_index).lower() in d["name"].lower():
                return i
        raise RuntimeError(f"No audio device matches '{name_or_index}'")
    for i, d in enumerate(devs):  # prefer a PreSonus, then anything with enough channels
        if "presonus" in d["name"].lower() and d["max_input_channels"] >= 2 and d["max_output_channels"] >= n_out:
            return i
    for i, d in enumerate(devs):
        if d["max_input_channels"] >= 4 and d["max_output_channels"] >= n_out:
            return i
    raise RuntimeError(f"No device with at least 4 inputs and {n_out} outputs. Use --device.")


def open_stream(engine, device, sr: int, block: int):
    import sounddevice as sd
    dev = pick_device(device, engine.n_in, engine.n_out)
    info = sd.query_devices(dev)
    n_in = min(engine.n_in, int(info["max_input_channels"]))
    n_out = min(engine.n_out, int(info["max_output_channels"]))
    status = {"xruns": 0}

    def cb(indata, outdata, frames, time_info, flags):
        if flags:
            status["xruns"] += 1
        inp = np.zeros((frames, engine.n_in), dtype=np.float32)
        inp[:, :n_in] = indata[:, :n_in]
        out = engine.process(inp)
        outdata[:] = out[:, :n_out]

    stream = sd.Stream(device=(dev, dev), samplerate=sr, blocksize=block, channels=(n_in, n_out),
                       dtype="float32", latency="low", callback=cb)
    stream.start()
    lat = stream.latency
    return stream, {"device": info["name"], "inputs": n_in, "outputs": n_out,
                    "io_latency_ms": [round(lat[0] * 1000, 1), round(lat[1] * 1000, 1)], "xruns": status}
