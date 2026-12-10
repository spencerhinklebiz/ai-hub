"""The surround engine: inputs -> stem splitter -> effects -> speakers.

Inputs (1-based, set in the layout): master L/R from the DJ mixer, the mixer's
FX send L/R, and a measurement mic. Every output passes through one engine
latency (the splitter's), then the per-speaker system layer (alignment delay,
level, polarity, high-pass, limiter). The DJ's booth and headphones come
straight from the mixer, so the DJ never hears this delay."""
from __future__ import annotations

import collections
import copy
import math
import queue
import threading

import numpy as np

from . import __version__
from .align import AlignRunner, suggest
from .beat import BeatClock
from .config import validate_layout
from .dsp import SOS, DelayLine, Limiter, db_to_gain
from .effects import ALL_EFFECTS
from .renderer import Renderer
from .rig import compute_alignment, ring_geometry
from .stems import StemSplitter

SYSTEM_SPEC = [
    {"key": "master", "label": "Master level", "kind": "float", "min": -60.0, "max": 6.0, "default": 0.0, "unit": "dB", "step": 0.5},
    {"key": "ring", "label": "Surround level", "kind": "float", "min": -30.0, "max": 10.0, "default": 0.0, "unit": "dB", "step": 0.5},
    {"key": "far", "label": "Far level", "kind": "float", "min": -30.0, "max": 10.0, "default": 0.0, "unit": "dB", "step": 0.5},
    {"key": "mains", "label": "Mains play the track", "kind": "bool", "default": True},
    {"key": "sensitivity", "label": "Attack sensitivity", "kind": "float", "min": 0.0, "max": 1.0, "default": 0.6, "step": 0.01},
    {"key": "vocal_focus", "label": "Vocal focus", "kind": "float", "min": 1.0, "max": 8.0, "default": 4.0, "step": 0.1},
    {"key": "mute", "label": "Mute everything", "kind": "bool", "default": False},
]


class Ctx:
    pass


class Engine:
    def __init__(self, layout: dict, sr: int = 48000, block: int = 512, n_in: int = 8, n_out: int = 8,
                 settings: dict | None = None):
        self.sr, self.block, self.n_in, self.n_out = sr, block, n_in, n_out
        self.splitter = StemSplitter(sr, 2048, 512)
        self.latency = self.splitter.latency
        tempo = (settings or {}).get("tempo", {})
        self.clock = BeatClock(sr, 512, self.latency, bpm=float(tempo.get("bpm", 126.0)), source=tempo.get("source", "auto"))
        self.effects = {cls.name: cls(sr, block) for cls in ALL_EFFECTS}
        self.sys = {s["key"]: s["default"] for s in SYSTEM_SPEC}
        self.automation = copy.deepcopy((settings or {}).get("automation", {"on_drop": [], "on_breakdown": []}))
        self.cmds: queue.Queue = queue.Queue()
        self.events: queue.Queue = queue.Queue()
        self.objects: list = []
        self.meters: dict = {}
        self.align: AlignRunner | None = None
        self.align_result: dict | None = None
        self.align_status = "idle"
        self.lock = threading.Lock()
        self.cpu = collections.deque(maxlen=50)
        self.in_l = DelayLine(sr)
        self.in_r = DelayLine(sr)
        self.snd_l = DelayLine(sr)
        self.snd_r = DelayLine(sr)
        self.set_layout(layout)
        for k, v in (settings or {}).get("params", {}).items():
            try:
                self.set_param(k, v)
            except (KeyError, ValueError):
                pass

    # -- layout --------------------------------------------------------------
    def set_layout(self, layout: dict) -> None:
        lay = validate_layout(layout)
        self.layout = lay
        self.alignment = compute_alignment(lay)
        self.renderer = Renderer(lay)
        self.geom = ring_geometry(lay)
        self.speakers = lay["speakers"]
        self.far_ids = [s["id"] for s in self.speakers if s["role"] == "far"]
        self.out_dl = {s["id"]: DelayLine(int(self.sr * 1.6)) for s in self.speakers}
        self.delay_samp = {sid: a["delay_ms"] / 1000.0 * self.sr for sid, a in self.alignment.items()}
        self.gain = {sid: db_to_gain(a["gain_db"]) for sid, a in self.alignment.items()}
        rhp = float(lay.get("ring_highpass_hz", 100) or 0)
        self.hpf = {s["id"]: SOS.highpass(rhp, self.sr, 2) for s in self.speakers if s["role"] in ("ring", "far") and rhp > 0}
        slp = float(lay.get("sub_lowpass_hz", 0) or 0)
        self.sub_lp = {s["id"]: SOS.lr4(slp, self.sr, "low") for s in self.speakers if s["role"] == "sub" and slp > 0}
        self.lim = {s["id"]: Limiter(0.98, 0.25, self.sr, self.block) for s in self.speakers}
        rd = np.array([self.delay_samp[i] for i in self.renderer.ids]) if self.renderer.n else np.zeros(0)
        self._render_delay = rd
        self._render_gain = np.array([self.gain[i] for i in self.renderer.ids]) if self.renderer.n else np.zeros(0)
        far_d = [self.delay_samp[i] for i in self.far_ids]
        self.far_comp = float(np.mean(far_d)) if far_d else float(np.max(rd) if rd.size else 0.0)
        far_xy = [s["pos"][:2] for s in self.speakers if s["role"] == "far"]
        self.far_xy = tuple(np.mean(far_xy, axis=0)) if far_xy else (0.0, -self.geom["ry"])
        self.far_fallback = self.renderer.gains(0.0, -self.geom["ry"], 0.6) if self.renderer.n else np.zeros(0)
        ctx = self._ctx(self.block)
        for fx in self.effects.values():
            fx.layout_changed(ctx)
        self.idx = {s["id"]: i for i, s in enumerate(self.speakers)}

    def slot_comp(self, g: np.ndarray) -> float:
        """Power-weighted system delay (samples) of a panned position."""
        if g.size == 0:
            return 0.0
        w = (g * self._render_gain) ** 2
        return float(np.sum(w * self._render_delay) / (np.sum(w) + 1e-12))

    # -- parameters ------------------------------------------------------------
    def set_param(self, key: str, value) -> None:
        group, _, k = key.partition(".")
        if group == "system":
            spec = next(s for s in SYSTEM_SPEC if s["key"] == k)
            if spec["kind"] == "float":
                value = float(np.clip(float(value), spec["min"], spec["max"]))
            else:
                value = bool(value)
            self.sys[k] = value
            if k == "vocal_focus":
                self.splitter.vocal_focus = value
            return
        if group not in self.effects:
            raise KeyError(key)
        self.effects[group].set(k, value)

    def get_params(self) -> dict:
        out = {f"system.{k}": v for k, v in self.sys.items()}
        for name, fx in self.effects.items():
            out.update({f"{name}.{k}": v for k, v in fx.p.items()})
        return out

    def schema(self) -> dict:
        return {"system": {"label": "System", "blurb": "", "params": SYSTEM_SPEC},
                **{name: {"label": fx.label, "blurb": fx.blurb, "params": fx.schema} for name, fx in self.effects.items()}}

    def command(self, cmd: dict) -> None:
        self.cmds.put(cmd)

    def _apply(self, cmd: dict) -> None:
        t = cmd.get("t")
        if t == "set":
            self.set_param(cmd["k"], cmd["v"])
        elif t == "toggle":
            group, _, k = cmd["k"].partition(".")
            cur = self.get_params().get(cmd["k"])
            self.set_param(cmd["k"], not cur)
        elif t == "trigger":
            fx = self.effects.get(cmd["fx"])
            if fx:
                if not fx.p.get("on") and cmd["fx"] in ("flyby", "reverb"):
                    fx.p["on"] = True
                fx.trigger(cmd["a"])
        elif t == "layout":
            self.set_layout(cmd["layout"])
        elif t == "bpm":
            self.clock.set_bpm(cmd["v"])
            if self.clock.source == "auto":
                self.clock.source = "manual"
        elif t == "tempo_source":
            self.clock.source = cmd["v"]
        elif t == "tap":
            self.clock.tap()
        elif t == "downbeat":
            self.clock.set_downbeat()
        elif t == "ext_beat":
            self.clock.external_beat(cmd.get("in_bar"), cmd.get("bpm"))
        elif t == "midi_tick":
            self.clock.midi_tick()
        elif t == "midi_start":
            self.clock.midi_start()
        elif t == "fake_drop":
            self._automation("drop", [])
            self.events.put({"type": "drop"})
        elif t == "automation":
            self.automation = cmd["v"]
        elif t == "align_start":
            mic = int(self.layout["inputs"].get("mic", 5)) - 1
            self.align = AlignRunner(self.sr, self.speakers, mic)
            self.align_status = "measuring"
            self.align_result = None

    def _automation(self, kind: str, events: list) -> None:
        for action in self.automation.get(f"on_{kind}", []):
            fx, _, a = action.partition(".")
            if fx in self.effects:
                if not a:
                    a = "fire"
                self.effects[fx].p["on"] = True
                self.effects[fx].trigger(a)
                events.append({"type": "fx", "name": fx, "state": f"auto {kind}"})

    # -- audio ---------------------------------------------------------------
    def _ctx(self, n: int) -> Ctx:
        c = Ctx()
        c.n, c.sr = n, self.sr
        c.renderer, c.geom = self.renderer, self.geom
        c.ring = np.zeros((self.renderer.n, n))
        c.far = np.zeros((max(len(self.far_ids), 1), n))
        c.events, c.objects = [], []
        c.slot_comp = self.slot_comp
        c.far_comp = getattr(self, "far_comp", 0.0)
        c.far_xy = getattr(self, "far_xy", (0.0, -5.0))
        c.bpm = self.clock.bpm
        c.beats = np.zeros(n)
        c.src = collections.defaultdict(lambda: np.zeros(n))
        return c

    def _in(self, inp: np.ndarray, ch: int) -> np.ndarray:
        if 1 <= ch <= inp.shape[1]:
            return inp[:, ch - 1].astype(np.float64)
        return np.zeros(inp.shape[0])

    def process(self, inp: np.ndarray) -> np.ndarray:
        """inp: (frames, n_in) float. Returns (frames, n_out) float32."""
        import time
        t0 = time.perf_counter()
        while True:
            try:
                self._apply(self.cmds.get_nowait())
            except queue.Empty:
                break
            except Exception as e:  # a bad command must never stop the audio
                self.events.put({"type": "error", "msg": str(e)})
        n = inp.shape[0]
        out = np.zeros((n, self.n_out), dtype=np.float32)
        if self.align is not None:
            return self._process_align(inp, out)
        lay = self.layout
        mL = self._in(inp, lay["inputs"]["master"][0])
        mR = self._in(inp, lay["inputs"]["master"][1])
        sL = self._in(inp, lay["inputs"]["send"][0])
        sR = self._in(inp, lay["inputs"]["send"][1])
        stems = self.splitter.process(mL, mR, self.sys["sensitivity"])
        L = self.latency
        for dl, x in ((self.in_l, mL), (self.in_r, mR), (self.snd_l, sL), (self.snd_r, sR)):
            dl.write(x)
        aL, aR = self.in_l.tap(L, n), self.in_r.tap(L, n)
        eL, eR = self.snd_l.tap(L, n), self.snd_r.tap(L, n)
        flux, low_e = self.splitter.take_features()
        events = self.clock.update(flux, low_e)
        for ev in list(events):
            if ev["type"] in ("drop", "breakdown"):
                self._automation(ev["type"], events)
        beats, beat_events = self.clock.advance(n)
        events += beat_events
        ctx = self._ctx(n)
        ctx.beats = beats
        ctx.bpm = self.clock.bpm
        src = ctx.src
        src.update(stems)
        src["master_l"], src["master_r"] = aL, aR
        src["master"] = 0.5 * (aL + aR)
        src["send_l"], src["send_r"] = eL, eR
        src["send"] = 0.5 * (eL + eR)
        for fx in self.effects.values():
            try:
                fx.run(ctx)
            except Exception as e:  # keep the show running; report the effect
                fx.p["on"] = False
                events.append({"type": "error", "msg": f"{fx.label} stopped: {e}"})
        events += ctx.events
        self.objects = ctx.objects
        if not self.far_ids and self.renderer.n:
            ctx.ring += self.far_fallback[:, None] * ctx.far[0][None, :]
        # assemble per-speaker feeds
        mains_on = self.sys["mains"]
        lf_split = lay.get("lf_split", "off") == "kick_mains"
        ring_g = db_to_gain(self.sys["ring"])
        far_g = db_to_gain(self.sys["far"])
        master_g = 0.0 if self.sys["mute"] else db_to_gain(self.sys["master"])
        ridx = {sid: i for i, sid in enumerate(self.renderer.ids)}
        fidx = {sid: i for i, sid in enumerate(self.far_ids)}
        meters = {}
        for s in self.speakers:
            sid, role = s["id"], s["role"]
            if role == "main":
                if mains_on:
                    base = aL if (s.get("side") or "L") == "L" else aR
                    if s.get("side") not in ("L", "R"):
                        base = 0.5 * (aL + aR)
                    feed = base - stems["bass"] + stems["kick"] if lf_split else base.copy()
                else:
                    feed = np.zeros(n)
                if sid in ridx:
                    feed = feed + ring_g * ctx.ring[ridx[sid]]
            elif role == "sub":
                feed = stems["bassline"].copy() if lf_split else 0.5 * (aL + aR)
                if sid in self.sub_lp:
                    feed = self.sub_lp[sid](feed)
                if not mains_on:
                    feed = np.zeros(n)
            elif role == "ring":
                feed = ring_g * ctx.ring[ridx[sid]] if sid in ridx else np.zeros(n)
            else:
                feed = far_g * ctx.far[fidx[sid]]
            if sid in self.hpf:
                feed = self.hpf[sid](feed)
            dl = self.out_dl[sid]
            dl.write(feed)
            y = dl.tap(self.delay_samp[sid], n) * (self.gain[sid] * master_g * s.get("polarity", 1))
            if s.get("mute"):
                y = np.zeros(n)
            y = self.lim[sid](y)
            ch = int(s["out"]) - 1
            if 0 <= ch < self.n_out:
                out[:, ch] += y.astype(np.float32)
            pk = float(np.max(np.abs(y))) if n else 0.0
            meters[sid] = [round(20 * math.log10(pk + 1e-9), 1), round(self.lim[sid].reduction_db, 1)]
        self.meters = meters
        for ev in events:
            self.events.put(ev)
        self.cpu.append((time.perf_counter() - t0) / (n / self.sr))
        return out

    def _process_align(self, inp: np.ndarray, out: np.ndarray) -> np.ndarray:
        r = self.align
        mic = inp[:, r.mic] if r.mic < inp.shape[1] else np.zeros(inp.shape[0])
        sid, sig = r.step(mic.astype(np.float64))
        if sid is not None:
            ch = int(next(s["out"] for s in self.speakers if s["id"] == sid)) - 1
            if 0 <= ch < self.n_out:
                out[:, ch] = sig.astype(np.float32)
            self.align_status = f"measuring {sid} ({r.i + 1}/{len(r.speakers)})"
        if r.done:
            self.align = None
            self.align_status = "analysing"
            threading.Thread(target=self._finish_align, args=(r,), daemon=True).start()
        return out

    def _finish_align(self, r: AlignRunner) -> None:
        try:
            measured = r.results()
            self.align_result = {"measured": measured, "suggested": suggest(self.layout, measured)}
            self.align_status = "done"
        except Exception as e:
            self.align_status = f"failed: {e}"

    # -- status ----------------------------------------------------------------
    def status(self) -> dict:
        return {"version": __version__, "bpm": round(self.clock.bpm, 2), "beat": round(self.clock.beat, 3),
                "in_bar": int((math.floor(self.clock.beat) - self.clock.bar_offset) % 4) + 1,
                "tempo_source": self.clock.source, "confidence": round(self.clock.confidence, 2),
                "latency_ms": round(self.latency / self.sr * 1000, 1),
                "cpu": round(float(np.mean(self.cpu)) * 100, 1) if self.cpu else 0.0,
                "align": self.align_status}

    def drain_events(self) -> list:
        out = []
        while True:
            try:
                out.append(self.events.get_nowait())
            except queue.Empty:
                return out
