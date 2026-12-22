import copy

import numpy as np
import pytest

from isv_surround.config import DEFAULT_LAYOUT, validate_layout
from isv_surround.engine import Engine
from isv_surround.render import render

SR, N = 48000, 512


def mk(**kw):
    e = Engine(validate_layout(DEFAULT_LAYOUT), SR, N, settings={"tempo": {"source": "manual", "bpm": 120.0}})
    for k, v in kw.items():
        e.set_param(k.replace("__", "."), v)
    return e


def feed(e, inp_fn, blocks):
    outs = []
    for b in range(blocks):
        outs.append(e.process(inp_fn(b)))
    return np.concatenate(outs)


def test_mains_are_the_track_delayed_by_the_engine_latency():
    e = mk()
    rng = np.random.default_rng(0)
    x = (rng.standard_normal((N * 40, 2)) * 0.2).astype(np.float32)
    def inp(b):
        a = np.zeros((N, 8), np.float32)
        a[:, :2] = x[b * N:(b + 1) * N]
        return a
    out = feed(e, inp, 40)
    L = e.latency
    assert np.allclose(out[L:, 0], x[:-L, 0], atol=1e-6)
    assert np.allclose(out[L:, 1], x[:-L, 1], atol=1e-6)
    assert np.max(np.abs(out[:, 3:])) == 0  # surrounds silent with every effect off


def test_kick_to_mains_bassline_to_subs_sums_back():
    lay = validate_layout(dict(DEFAULT_LAYOUT, lf_split="kick_mains"))
    # line the sub up with the mains exactly so the sum can be checked sample for sample
    sub = next(s for s in lay["speakers"] if s["role"] == "sub")
    from isv_surround.rig import compute_alignment
    sub["delay_trim_ms"] = -compute_alignment(lay)["subs"]["delay_ms"]
    e = Engine(lay, SR, N, settings={"tempo": {"source": "manual", "bpm": 120.0}})
    t = np.arange(N * 60) / SR
    x = 0.4 * np.sin(2 * np.pi * 55 * t) + 0.2 * np.sin(2 * np.pi * 1000 * t)
    def inp(b):
        a = np.zeros((N, 8), np.float32)
        a[:, 0] = a[:, 1] = x[b * N:(b + 1) * N]
        return a
    out = feed(e, inp, 60)
    sub_delay = int(round(e.alignment["subs"]["delay_ms"] / 1000 * SR))
    assert sub_delay == 0
    total = out[:, 0] + out[:, 2]  # main L + sub
    L = e.latency
    assert np.max(np.abs(total[L + 8192:] - x[8192:len(total) - L])) < 1e-6


def test_orbit_echoes_land_on_the_beat_and_move():
    e = mk(orbit__on=True, orbit__time="1/4", orbit__feedback=0.8, orbit__spread=0.0)
    T = int(0.5 * SR)  # quarter note at 120 BPM
    def inp(b):
        a = np.zeros((N, 8), np.float32)
        if b == 4:
            a[0, 2] = a[0, 3] = 1.0
        return a
    out = feed(e, inp, int(4.5 * SR / N))
    t0 = 4 * N + e.latency
    seen = []
    for k in range(1, 7):
        win = out[t0 + k * T - 2400: t0 + k * T + 2400]
        energy = np.sum(win.astype(float) ** 2, axis=0)
        ch = int(np.argmax(energy))
        # energy-weighted arrival over all outputs, relative to the beat grid
        p = np.sum(win.astype(float) ** 2, axis=1)
        centroid = np.sum(np.arange(len(p)) * p) / np.sum(p) - 2400
        assert abs(centroid) < 0.004 * SR, f"echo {k} is {centroid / SR * 1000:.1f} ms off the beat"
        seen.append(ch)
    assert len(set(seen)) >= 4  # the repeats travel around the room


def test_chase_steps_follow_the_beat_and_report_speakers():
    e = mk(chase__on=True, chase__step="1/4", chase__pattern="circle")
    def inp(b):
        return np.full((N, 8), 0.1, np.float32)
    feed(e, inp, int(3 * SR / N))
    evs = [x for x in e.drain_events() if x["type"] == "chase"]
    assert len(evs) >= 5
    order = [x["index"] for x in evs]
    assert len(set(order)) == e.renderer.n
    angles = e.renderer.angles[order[:e.renderer.n]]
    assert np.all(np.diff(np.unwrap(np.radians(angles))) > 0)  # clockwise


def test_all_effects_on_is_stable():
    e = mk()
    for fx in e.effects.values():
        fx.p["on"] = True
    def cb(b, eng):
        if b == 100:
            eng.command({"t": "trigger", "fx": "flyby", "a": "fire"})
            eng.command({"t": "trigger", "fx": "reverb", "a": "throw"})
            eng.command({"t": "trigger", "fx": "reverb", "a": "grow"})
            eng.command({"t": "set", "k": "grains.freeze", "v": True})
    out = render(e, None, 12, on_block=cb)
    assert np.all(np.isfinite(out))
    assert np.max(np.abs(out)) <= 0.98 + 1e-6
    assert np.mean(np.abs(out[:, 3:])) > 1e-4  # surrounds active
    assert not [x for x in e.drain_events() if x["type"] == "error"]


def test_bad_command_does_not_stop_audio():
    e = mk()
    e.command({"t": "set", "k": "nope.nothing", "v": 1})
    e.command({"t": "set", "k": "orbit.time", "v": "1/3"})
    out = e.process(np.zeros((N, 8), np.float32))
    assert out.shape == (N, 8)
    assert len([x for x in e.drain_events() if x["type"] == "error"]) == 2


def test_far_speaker_gets_throw():
    e = mk(reverb__on=True, reverb__level=0.0)
    def inp(b):
        a = np.zeros((N, 8), np.float32)
        a[:, 2] = a[:, 3] = 0.3 * np.sin(np.arange(N) * 0.05)
        return a
    e.command({"t": "trigger", "fx": "reverb", "a": "throw"})
    out = feed(e, inp, int(2.5 * SR / N))
    assert np.max(np.abs(out[:, 5])) > 0.01  # output 6 = far speaker
