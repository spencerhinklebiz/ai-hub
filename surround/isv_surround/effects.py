"""Surround effects. Each effect reads mono sources from the context and adds
per-speaker signals into ctx.ring (the rendered speakers) or ctx.far (far
speakers such as the ridge). Parameters are described by a schema so the web
page can draw controls without knowing each effect."""
from __future__ import annotations

import math

import numpy as np

from .dsp import SOS, Crossover, DelayLine, Decorrelator, OnePoleLP, TransientSplitter, hadamard
from .rig import angle_pos

SOURCES = ["send", "master", "kick", "bassline", "drums", "vocal", "tonal", "side", "attack", "tail"]
DIVS = {"1/16": 0.25, "1/8": 0.5, "1/8d": 0.75, "1/4": 1.0, "1/4d": 1.5, "1/2": 2.0,
        "1 bar": 4.0, "2 bars": 8.0, "4 bars": 16.0, "8 bars": 32.0}


def F(key, label, lo, hi, default, unit="", step=None):
    return {"key": key, "label": label, "kind": "float", "min": lo, "max": hi, "default": default,
            "unit": unit, "step": step or (hi - lo) / 200.0}


def C(key, label, options, default):
    return {"key": key, "label": label, "kind": "choice", "options": list(options), "default": default}


def B(key, label, default):
    return {"key": key, "label": label, "kind": "bool", "default": default}


def T(key, label):
    return {"key": key, "label": label, "kind": "trigger", "default": None}


class Effect:
    name = "effect"
    label = "Effect"
    blurb = ""
    spec: list = []

    def __init__(self, sr: int, block: int):
        self.sr, self.block = sr, block
        base = [B("on", "On", False), F("level", "Level", 0.0, 1.5, 0.8)]
        self.schema = base + self.spec
        self.p = {s["key"]: s["default"] for s in self.schema if s["kind"] != "trigger"}
        self.active_objects: list = []

    def set(self, key: str, value) -> None:
        spec = next((s for s in self.schema if s["key"] == key), None)
        if spec is None:
            raise KeyError(f"{self.name}.{key}")
        if spec["kind"] == "trigger":
            self.trigger(key)
            return
        if spec["kind"] == "float":
            value = float(np.clip(float(value), spec["min"], spec["max"]))
        elif spec["kind"] == "bool":
            value = bool(value)
        elif spec["kind"] == "choice" and value not in spec["options"]:
            raise ValueError(f"{self.name}.{key}: {value!r} not in {spec['options']}")
        self.p[key] = value
        self.on_param(key)

    def on_param(self, key: str) -> None:
        pass

    def trigger(self, action: str) -> None:
        pass

    def layout_changed(self, ctx) -> None:
        pass

    def beat_len(self, ctx, div_key: str) -> float:
        return DIVS[self.p[div_key]] * 60.0 / ctx.bpm * self.sr

    def run(self, ctx) -> None:
        if self.p.get("on") and ctx.renderer.n:
            self.process(ctx)

    def process(self, ctx) -> None:
        raise NotImplementedError


# ---------------------------------------------------------------------------
class OrbitDelay(Effect):
    name, label = "orbit", "Orbit Delay"
    blurb = "Each repeat moves to the next spot around the room."
    spec = [C("source", "Source", SOURCES, "send"), C("time", "Time", list(DIVS)[:7], "1/8d"),
            F("feedback", "Feedback", 0.0, 0.95, 0.6), F("slots", "Spots", 3, 16, 8, step=1),
            C("direction", "Direction", ["clockwise", "counter", "across", "random"], "clockwise"),
            F("start", "Start angle", 0, 359, 45, "°", 1), F("spread", "Spread", 0.0, 1.0, 0.2),
            F("tone", "Tone", 800, 16000, 6000, "Hz", 50), F("lowcut", "Low cut", 80, 1200, 250, "Hz", 10),
            B("beat_lock", "Keep echoes on the beat", True)]

    def __init__(self, sr, block):
        super().__init__(sr, block)
        self.n_slots = 0
        self.xbuf = DelayLine(sr * 4)
        self.hp = SOS.highpass(250, sr)
        self.lines: list[DelayLine] = []
        self.lps: list[OnePoleLP] = []
        self._dirty = True

    def on_param(self, key):
        if key in ("slots", "direction", "start", "spread"):
            self._dirty = True
        if key == "lowcut":
            self.hp = SOS.highpass(self.p["lowcut"], self.sr)
        if key == "tone":
            for lp in self.lps:
                lp.set(self.p["tone"])

    def layout_changed(self, ctx):
        self._dirty = True

    def _setup(self, ctx):
        n = int(self.p["slots"])
        if n != self.n_slots:
            self.lines = [DelayLine(self.sr * 4) for _ in range(n)]
            self.lps = [OnePoleLP(self.p["tone"], self.sr) for _ in range(n)]
            self.n_slots = n
        step = 360.0 / n
        d = self.p["direction"]
        if d == "clockwise":
            ang = [self.p["start"] + k * step for k in range(n)]
        elif d == "counter":
            ang = [self.p["start"] - k * step for k in range(n)]
        elif d == "across":
            ang = [self.p["start"] + (k // 2) * step + (k % 2) * 180.0 for k in range(n)]
        else:
            rng = np.random.default_rng(7)
            ang = list(self.p["start"] + rng.permutation(n) * step)
        self.pos = [angle_pos(a % 360, ctx.geom) for a in ang]
        self.gains = [ctx.renderer.gains(x, y, self.p["spread"]) for x, y in self.pos]
        self.comp = [ctx.slot_comp(g) for g in self.gains]
        self._dirty = False

    def process(self, ctx):
        if self._dirty:
            self._setup(ctx)
        n, N = ctx.n, self.n_slots
        T = self.beat_len(ctx, "time")
        comp = self.comp if self.p["beat_lock"] else [0.0] * N
        x = self.hp(ctx.src[self.p["source"]])
        self.xbuf.write(x)
        fb = self.p["feedback"]
        outs = []
        for i in range(N):
            if i == 0:
                o = self.xbuf.tap(max(T - comp[0], 0), n) + self.lines[0].peek(T - comp[0] + comp[N - 1], n)
            else:
                o = self.lines[i].peek(T - comp[i] + comp[i - 1], n)
            outs.append(o)
        for i in range(N):
            self.lines[i].write(fb * self.lps[i](outs[i - 1]))
        lvl = self.p["level"]
        objs = []
        for i, o in enumerate(outs):
            ctx.ring += (lvl * self.gains[i])[:, None] * o[None, :]
            e = float(np.sqrt(np.mean(o * o)))
            if e > 1e-4:
                objs.append(("orbit", self.pos[i][0], self.pos[i][1], e))
        ctx.objects.extend(objs)


# ---------------------------------------------------------------------------
class Upmixer(Effect):
    name, label = "upmix", "Upmixer"
    blurb = "Sends the width of any stereo track out to the room; the centre stays on the mains."
    spec = [F("reject", "Centre removal", 0.0, 1.0, 0.75), F("lowcut", "Low cut", 80, 600, 150, "Hz", 10),
            F("highcut", "High cut", 3000, 18000, 12000, "Hz", 100), F("rear", "Front / rear", -1.0, 1.0, 0.3)]

    def __init__(self, sr, block):
        super().__init__(sr, block)
        self.p["level"] = 0.6
        self._mk_filters()
        self.dec: list[Decorrelator] = []
        self.w = np.zeros(0)

    def _mk_filters(self):
        self.bpA = SOS.bandpass(self.p["lowcut"], self.p["highcut"], self.sr)
        self.bpB = SOS.bandpass(self.p["lowcut"], self.p["highcut"], self.sr)

    def on_param(self, key):
        if key in ("lowcut", "highcut"):
            self._mk_filters()
        if key == "rear":
            self.w = np.zeros(0)

    def layout_changed(self, ctx):
        self.dec = [Decorrelator(self.sr, 10 + i) for i in range(ctx.renderer.n)]
        self.w = np.zeros(0)

    def process(self, ctx):
        r = ctx.renderer
        if len(self.dec) != r.n:
            self.layout_changed(ctx)
        if self.w.shape[0] != r.n:
            xmax = max(float(np.max(np.abs(r.xy[:, 0]))), 1.0)
            ymax = max(float(np.max(np.abs(r.xy[:, 1]))), 1.0)
            self.left = np.clip(0.5 - r.xy[:, 0] / (2 * xmax), 0, 1)
            back = np.clip(-r.xy[:, 1] / ymax, -1, 1)  # 1 at the back, -1 at the front
            self.w = np.clip(1.0 + self.p["rear"] * back, 0.0, 2.0) / math.sqrt(max(r.n, 1))
        a = self.p["reject"]
        L, R = ctx.src["master_l"], ctx.src["master_r"]
        A = self.bpA(L - a * R)
        Bv = self.bpB(R - a * L)
        lvl = self.p["level"]
        for j in range(r.n):
            sig = self.left[j] * A + (1 - self.left[j]) * Bv
            ctx.ring[j] += lvl * self.w[j] * self.dec[j](sig)


# ---------------------------------------------------------------------------
class Bloom(Effect):
    name, label = "bloom", "Bloom (transient split)"
    blurb = "Hits stay up front; their tails open out into the room."
    spec = [C("source", "Source", ["master", "send", "drums", "vocal", "tonal"], "master"),
            F("sensitivity", "Sensitivity", 0.0, 1.0, 0.6), F("lowcut", "Low cut", 100, 1000, 250, "Hz", 10),
            F("rear", "Front / rear", -1.0, 1.0, 0.5)]

    def __init__(self, sr, block):
        super().__init__(sr, block)
        self.p["level"] = 0.6
        self.ts = TransientSplitter(sr)
        self.hp = SOS.highpass(250, sr)
        self.dec: list[Decorrelator] = []

    def on_param(self, key):
        if key == "lowcut":
            self.hp = SOS.highpass(self.p["lowcut"], self.sr)

    def layout_changed(self, ctx):
        self.dec = [Decorrelator(self.sr, 40 + i, stages=4, g=0.6) for i in range(ctx.renderer.n)]

    def process(self, ctx):
        r = ctx.renderer
        if len(self.dec) != r.n:
            self.layout_changed(ctx)
        src = self.p["source"]
        if src == "master":
            tail = ctx.src["tail"]
        else:
            _, tail = self.ts(ctx.src[src], self.p["sensitivity"])
        tail = self.hp(tail)
        ymax = max(float(np.max(np.abs(r.xy[:, 1]))), 1.0)
        w = np.clip(1.0 + self.p["rear"] * np.clip(-r.xy[:, 1] / ymax, -1, 1), 0, 2) / math.sqrt(r.n)
        lvl = self.p["level"]
        for j in range(r.n):
            ctx.ring[j] += lvl * w[j] * self.dec[j](tail)


# ---------------------------------------------------------------------------
MOTIONS = ["still", "orbit", "counter", "pendulum", "wander"]


class BandZones(Effect):
    name, label = "bands", "Band Zones"
    blurb = "Splits the track into three bands and places or moves each one."
    spec = [C("source", "Source", ["master", "send", "tonal", "drums"], "master"),
            F("x1", "Split 1", 300, 1500, 700, "Hz", 10), F("x2", "Split 2", 1500, 8000, 3500, "Hz", 50),
            F("low_angle", "Low-mid angle", 0, 359, 0, "°", 1), C("low_motion", "Low-mid motion", MOTIONS, "still"),
            F("mid_angle", "Mid angle", 0, 359, 90, "°", 1), C("mid_motion", "Mid motion", MOTIONS, "pendulum"),
            F("high_angle", "High angle", 0, 359, 180, "°", 1), C("high_motion", "High motion", MOTIONS, "orbit"),
            C("rate", "One lap every", ["1 bar", "2 bars", "4 bars", "8 bars"], "4 bars"),
            F("spread", "Spread", 0.0, 1.0, 0.35), F("drift", "Drift (highs to the back)", 0.0, 1.0, 0.0)]

    def __init__(self, sr, block):
        super().__init__(sr, block)
        self.p["level"] = 0.5
        self._mk()
        self.prev = None
        self.wander = np.zeros(3)

    def _mk(self):
        self.hp = SOS.lr4(160, self.sr, "high")
        self.xo = Crossover([self.p["x1"], self.p["x2"]], self.sr)

    def on_param(self, key):
        if key in ("x1", "x2"):
            self._mk()

    def _angles(self, beat: float) -> list[float]:
        lap = DIVS[self.p["rate"]]
        out = []
        for i, b in enumerate(("low", "mid", "high")):
            a = self.p[f"{b}_angle"]
            m = self.p[f"{b}_motion"]
            ph = beat / lap
            if m == "orbit":
                a += 360.0 * ph
            elif m == "counter":
                a -= 360.0 * ph
            elif m == "pendulum":
                a += 70.0 * math.sin(2 * math.pi * ph)
            elif m == "wander":
                self.wander[i] += np.random.default_rng().normal(0, 2.0)
                a += self.wander[i]
            target = 180.0 if b == "high" else (90.0 if b == "mid" else a)
            a += (((target - a) + 180) % 360 - 180) * self.p["drift"] * (1.0 if b != "low" else 0.0)
            out.append(a % 360)
        return out

    def process(self, ctx):
        x = self.hp(ctx.src[self.p["source"]])
        bands = self.xo(x)
        a0 = self._angles(float(ctx.beats[0]))
        a1 = self._angles(float(ctx.beats[-1]))
        lvl = self.p["level"]
        for i, b in enumerate(bands):
            p0 = angle_pos(a0[i], ctx.geom)
            p1 = angle_pos(a1[i], ctx.geom)
            g0 = ctx.renderer.gains(*p0, self.p["spread"])
            g1 = ctx.renderer.gains(*p1, self.p["spread"])
            ctx.ring += lvl * ctx.renderer.mix(b, g0, g1)
            ctx.objects.append((("low-mid", "mid", "high")[i], p1[0], p1[1], float(np.sqrt(np.mean(b * b)))))


# ---------------------------------------------------------------------------
PATTERNS = ["circle", "counter", "zigzag", "front_back", "across", "bounce", "random"]


class Chase(Effect):
    name, label = "chase", "Spatial Chase"
    blurb = "A beat-synced gate that steps the sound from speaker to speaker, like a light chase."
    spec = [C("source", "Source", SOURCES, "send"), C("step", "Step", ["1/16", "1/8", "1/4", "1/2"], "1/8"),
            C("pattern", "Pattern", PATTERNS, "circle"), F("gate", "Gate length", 0.05, 1.0, 0.6),
            F("spread", "Spread", 0.0, 1.0, 0.05), B("lights", "Send steps to the lights", True)]

    def __init__(self, sr, block):
        super().__init__(sr, block)
        self.order: list[int] = []
        self.last_step = None
        self.table = None

    def on_param(self, key):
        if key in ("pattern", "spread"):
            self.table = None

    def layout_changed(self, ctx):
        self.table = None

    def _build(self, ctx):
        r = ctx.renderer
        by_angle = list(np.argsort(r.angles))
        pat = self.p["pattern"]
        if pat == "circle":
            order = by_angle
        elif pat == "counter":
            order = by_angle[::-1]
        elif pat == "zigzag":
            front_to_back = list(np.argsort(-r.xy[:, 1]))
            lefts = [i for i in front_to_back if r.xy[i, 0] <= 0]
            rights = [i for i in front_to_back if r.xy[i, 0] > 0]
            order = [v for pair in zip(lefts, rights) for v in pair] + lefts[len(rights):] + rights[len(lefts):]
        elif pat == "front_back":
            front = [i for i in range(r.n) if r.xy[i, 1] >= 0]
            back = [i for i in range(r.n) if r.xy[i, 1] < 0]
            order = [front, back]
        elif pat == "across":
            order = []
            for i in by_angle[: (r.n + 1) // 2]:
                opp = int(np.argmin(np.abs(((r.angles - r.angles[i] - 180) + 180) % 360 - 180)))
                order += [i, opp]
        elif pat == "bounce":
            order = by_angle + by_angle[-2:0:-1]
        else:
            order = list(np.random.default_rng(3).permutation(r.n)) * 2
        rows = []
        for o in order:
            ids = o if isinstance(o, list) else [o]
            g = np.zeros(r.n)
            for i in ids:
                g += r.gains(r.xy[i, 0], r.xy[i, 1], self.p["spread"])
            rows.append(g / np.sqrt(np.sum(g * g) + 1e-12))
        self.order = [o if isinstance(o, list) else [o] for o in order]
        self.table = np.array(rows)

    def process(self, ctx):
        if self.table is None:
            self._build(ctx)
        spb = 1.0 / DIVS[self.p["step"]]
        steps_f = ctx.beats * spb
        steps = np.floor(steps_f).astype(np.int64)
        ph = steps_f - steps
        gate = self.p["gate"]
        env = np.clip((gate - ph) / 0.06, 0, 1) * np.clip(ph / 0.01, 0, 1)
        idx = steps % len(self.table)
        g = self.table[idx]  # (n, speakers)
        x = ctx.src[self.p["source"]] * env * self.p["level"]
        ctx.ring += (g * x[:, None]).T
        r = ctx.renderer
        for s in np.unique(steps):
            if s != self.last_step:
                self.last_step = int(s)
                spk = self.order[int(s) % len(self.order)]
                i = int(spk[0])
                if self.p["lights"]:
                    ctx.events.append({"type": "chase", "step": int(s) % len(self.order), "speaker": r.ids[i],
                                       "index": i, "x": float(r.xy[i, 0]), "y": float(r.xy[i, 1])})
        cur = self.order[int(steps[-1]) % len(self.order)][0]
        ctx.objects.append(("chase", float(r.xy[cur, 0]), float(r.xy[cur, 1]), float(np.sqrt(np.mean(x * x)))))


# ---------------------------------------------------------------------------
class FlyBy(Effect):
    name, label = "flyby", "Fly-by"
    blurb = "A sound that swoops through the room, with Doppler pitch bend."
    spec = [C("source", "Source", ["riser", "send", "vocal", "drums", "master"], "riser"),
            C("path", "Path", ["left_to_right", "right_to_left", "front_to_back", "back_to_front", "circle", "spiral_in"], "front_to_back"),
            C("length", "Length", ["1/2", "1 bar", "2 bars", "4 bars", "8 bars"], "2 bars"),
            F("doppler", "Doppler", 0.0, 1.0, 0.6), F("reach", "Reach", 1.0, 4.0, 2.0),
            B("quantize", "Start on the next beat", True), T("fire", "Fire")]

    def __init__(self, sr, block):
        super().__init__(sr, block)
        self.p["on"] = True
        self.armed = False
        self.active = False
        self.t = 0
        self.dur = 1
        self.dl = DelayLine(sr * 2)
        self.noise = np.random.default_rng(5)
        self.nlp = OnePoleLP(400, sr)
        self.g_prev = None

    def trigger(self, action):
        if action == "fire":
            self.armed = True

    def _path(self, p: np.ndarray, geom) -> tuple[np.ndarray, np.ndarray]:
        R = self.p["reach"]
        rx, ry = geom["rx"], geom["ry"]
        path = self.p["path"]
        if path in ("left_to_right", "right_to_left"):
            s = -1 if path == "left_to_right" else 1
            return s * rx * R * (1 - 2 * p), np.zeros_like(p) + 0.2 * ry
        if path in ("front_to_back", "back_to_front"):
            s = 1 if path == "front_to_back" else -1
            return np.zeros_like(p) + 0.15 * rx, s * ry * R * (1 - 2 * p)
        if path == "circle":
            a = 2 * np.pi * p
            return rx * np.sin(a), ry * np.cos(a)
        a = 4 * np.pi * p
        rad = R * (1 - p) + 0.05
        return rx * rad * np.sin(a), ry * rad * np.cos(a)

    def process(self, ctx):
        n = ctx.n
        src = self.p["source"]
        if src == "riser":
            x = np.zeros(n)
        else:
            x = ctx.src[src]
        if self.armed:
            start = 0
            if self.p["quantize"]:
                nxt = math.ceil(ctx.beats[0] - 1e-9)
                hits = np.nonzero(ctx.beats >= nxt)[0]
                start = int(hits[0]) if len(hits) else n
            if start < n:
                self.armed = False
                self.active = True
                self.t = -start
                self.dur = int(DIVS[self.p["length"]] * 60.0 / ctx.bpm * self.sr)
                ctx.events.append({"type": "fx", "name": "flyby", "state": "start", "path": self.p["path"]})
        if not self.active:
            self.dl.write(x)
            return
        tt = self.t + np.arange(n)
        p = np.clip(tt / self.dur, 0, 1)
        live = (tt >= 0) & (tt < self.dur)
        if src == "riser":
            noise = self.noise.standard_normal(n) * 0.5
            self.nlp.set(300 + 9000 * float(p[-1]) ** 2)
            x = self.nlp(noise) * np.sin(np.pi * p) ** 0.7
        self.dl.write(x)
        px, py = self._path(p, ctx.geom)
        r = np.sqrt(px * px + py * py + 1.0)
        delays = self.p["doppler"] * r / 343.0 * self.sr + 4.0
        y = self.dl.tap_frac(delays) * live / np.maximum(r / max(ctx.geom["ry"], 1.0), 0.5)
        g0 = ctx.renderer.gains(float(px[0]), float(py[0]), 0.1)
        g1 = ctx.renderer.gains(float(px[-1]), float(py[-1]), 0.1)
        ctx.ring += self.p["level"] * ctx.renderer.mix(y, g0, g1)
        ctx.objects.append(("flyby", float(px[-1]), float(py[-1]), float(np.sqrt(np.mean(y * y)))))
        self.t += n
        if self.t >= self.dur:
            self.active = False
            ctx.events.append({"type": "fx", "name": "flyby", "state": "end"})


# ---------------------------------------------------------------------------
class SpatialReverb(Effect):
    name, label = "reverb", "Spatial Reverb + Far Throw"
    blurb = "A reverb with a different tail in every speaker, plus throws to the far speakers."
    spec = [C("source", "Source", ["send", "master", "tail", "vocal", "tonal", "drums"], "send"),
            F("size", "Size", 0.5, 2.5, 1.2), F("decay", "Decay", 0.5, 12.0, 3.5, "s", 0.1),
            F("damping", "Damping", 1000, 16000, 6500, "Hz", 100), F("predelay", "Pre-delay", 0, 200, 25, "ms", 1),
            F("lowcut", "Low cut", 80, 800, 200, "Hz", 10), F("far", "Far speaker send", 0.0, 1.0, 0.7),
            C("throw_time", "Throw echo", ["1/4", "1/4d", "1/2", "1 bar"], "1/4d"),
            F("throw_fb", "Throw echo feedback", 0.0, 0.9, 0.5), F("throw_level", "Throw level", 0.0, 1.5, 1.0), C("grow_len", "Grow over", ["2 bars", "4 bars", "8 bars"], "4 bars"),
            T("throw", "Throw"), T("grow", "Grow / release")]

    BASE_MS = np.array([31.3, 37.1, 41.9, 47.3, 53.7, 59.1, 67.3, 73.9])

    def __init__(self, sr, block):
        super().__init__(sr, block)
        self.p["level"] = 0.5
        self.lines = [DelayLine(sr) for _ in range(8)]
        self.damp = [OnePoleLP(self.p["damping"], sr) for _ in range(8)]
        self.H = hadamard(8)
        self.pre = DelayLine(sr)
        self.hp = SOS.highpass(200, sr)
        self.inj = np.array([1, -1, 1, -1, 1, -1, 1, -1], dtype=float) / math.sqrt(8)
        self.throw_dl = DelayLine(sr * 4)
        self.throw_lp = OnePoleLP(5000, sr)
        self.throw_left = 0
        self.grow = 0.0  # 0..1 macro amount
        self.grow_target = 0.0
        self.mix_cache = None

    def on_param(self, key):
        if key == "damping":
            for d in self.damp:
                d.set(self.p["damping"])
        if key == "lowcut":
            self.hp = SOS.highpass(self.p["lowcut"], self.sr)

    def layout_changed(self, ctx):
        self.mix_cache = None

    def trigger(self, action):
        if action == "throw":
            self.throw_left = -1  # filled in process (needs tempo)
        elif action == "grow":
            self.grow_target = 0.0 if self.grow_target > 0.5 else 1.0

    def _mix(self, n_spk: int) -> np.ndarray:
        if self.mix_cache is None or self.mix_cache.shape[0] != n_spk:
            m = np.zeros((n_spk, 8))
            for j in range(n_spk):
                m[j, j % 8] = 1.0
                m[j, (j + 3) % 8] = -0.7
                m[j, (j + 5) % 8] = 0.5
            self.mix_cache = m / np.linalg.norm(m, axis=1, keepdims=True)
        return self.mix_cache

    def process(self, ctx):
        n = ctx.n
        # grow macro moves slowly toward its target over grow_len
        glen = DIVS[self.p["grow_len"]] * 60.0 / ctx.bpm * self.sr
        stepg = n / max(glen, 1.0)
        self.grow += float(np.clip(self.grow_target - self.grow, -stepg * 2, stepg))
        size = self.p["size"] * (1 + 0.6 * self.grow)
        decay = self.p["decay"] * (1 + 1.5 * self.grow)
        lens = np.maximum(self.BASE_MS * size / 1000.0 * self.sr, n + 1)
        g = 10 ** (-3.0 * lens / (decay * self.sr))
        x = self.hp(ctx.src[self.p["source"]])
        # throw: open a one-beat gate on the source into the far echo + reverb
        if self.throw_left == -1:
            self.throw_left = int(60.0 / ctx.bpm * self.sr)
            ctx.events.append({"type": "fx", "name": "throw", "state": "start"})
        throw_in = np.zeros(n)
        if self.throw_left > 0:
            k = min(self.throw_left, n)
            throw_in[:k] = x[:k] * 1.5
            self.throw_left -= k
        self.pre.write(x + throw_in)
        xin = self.pre.tap(self.p["predelay"] / 1000.0 * self.sr, n)
        outs = np.stack([self.lines[i].peek(lens[i], n) for i in range(8)])
        fb = self.H @ outs
        for i in range(8):
            self.lines[i].write(self.damp[i](fb[i] * g[i]) + self.inj[i] * xin)
        lvl = self.p["level"] * (1 + 0.8 * self.grow)
        nr = ctx.renderer.n
        ctx.ring += lvl * (self._mix(nr) @ outs) * (1.0 / math.sqrt(2))
        # far speakers: their own blend of lines + the throw echo
        T = DIVS[self.p["throw_time"]] * 60.0 / ctx.bpm * self.sr - ctx.far_comp
        echo = self.throw_dl.peek(max(T, n), n)
        self.throw_dl.write(throw_in + self.p["throw_fb"] * self.throw_lp(echo))
        far_tail = (outs[1] - outs[4] + outs[6]) / math.sqrt(3)
        ctx.far += (self.p["far"] * lvl * far_tail + self.p["throw_level"] * echo)[None, :]
        if np.any(echo != 0):
            ctx.objects.append(("throw", ctx.far_xy[0], ctx.far_xy[1], float(np.sqrt(np.mean(echo * echo)))))


# ---------------------------------------------------------------------------
class GrainCloud(Effect):
    name, label = "grains", "Grain Cloud"
    blurb = "Freezes a moment and scatters tiny slices of it around the room."
    spec = [C("source", "Source", ["send", "master", "vocal", "tonal", "drums"], "send"),
            F("density", "Density", 1, 60, 16, "/s", 1), F("grain", "Grain size", 20, 400, 120, "ms", 5),
            F("window", "Memory", 0.2, 4.0, 1.5, "s", 0.1), C("pitch", "Pitch", ["0", "+12", "-12", "octaves"], "0"),
            F("scatter", "Scatter", 0.0, 1.0, 0.8), B("freeze", "Freeze", False)]

    def __init__(self, sr, block):
        super().__init__(sr, block)
        self.p["level"] = 0.6
        self.buf = np.zeros(sr * 8)
        self.size = sr * 8
        self.wpos = 0  # absolute samples written
        self.grains: list[dict] = []
        self.rng = np.random.default_rng(11)
        self.center = 0.0

    def process(self, ctx):
        n = ctx.n
        if not self.p["freeze"]:
            idx = (self.wpos + np.arange(n)) % self.size
            self.buf[idx] = ctx.src[self.p["source"]]
            self.wpos += n
        L = int(self.p["grain"] / 1000.0 * self.sr)
        count = self.rng.poisson(self.p["density"] * n / self.sr)
        self.center = (self.center + 360.0 * n / self.sr / 8.0) % 360
        for _ in range(count):
            if len(self.grains) > 48:
                break
            pitch = self.p["pitch"]
            rate = {"0": 1.0, "+12": 2.0, "-12": 0.5}.get(pitch, float(self.rng.choice([0.5, 1.0, 2.0])))
            back = L * rate + self.rng.uniform(0, self.p["window"] * self.sr)
            ang = self.center + self.rng.uniform(-180, 180) * self.p["scatter"]
            x, y = angle_pos(ang % 360, ctx.geom, self.rng.uniform(0.6, 1.0))
            self.grains.append({"start": self.wpos - back, "rate": rate, "L": L, "age": -int(self.rng.integers(0, n)),
                                "g": ctx.renderer.gains(x, y, 0.15), "xy": (x, y)})
        lvl = self.p["level"]
        keep = []
        for gr in self.grains:
            k = np.arange(n) + gr["age"]
            live = (k >= 0) & (k < gr["L"])
            if np.any(live):
                pos = gr["start"] + gr["rate"] * np.clip(k, 0, gr["L"])
                i0 = np.floor(pos).astype(np.int64)
                fr = pos - i0
                a = self.buf[i0 % self.size]
                b = self.buf[(i0 + 1) % self.size]
                win = np.sin(np.pi * np.clip(k, 0, gr["L"]) / gr["L"]) ** 2 * live
                s = (a + (b - a) * fr) * win * lvl * 0.7
                ctx.ring += gr["g"][:, None] * s[None, :]
            gr["age"] += n
            if gr["age"] < gr["L"]:
                keep.append(gr)
        self.grains = keep
        for gr in self.grains[:6]:
            ctx.objects.append(("grain", gr["xy"][0], gr["xy"][1], 0.05))


# ---------------------------------------------------------------------------
class DragPad(Effect):
    name, label = "pad", "Drag Pad"
    blurb = "Put a sound anywhere in the room with your finger."
    spec = [C("source", "Source", SOURCES, "send"), F("x", "X", -1.0, 1.0, 0.0), F("y", "Y", -1.0, 1.0, -0.8),
            F("spread", "Spread", 0.0, 1.0, 0.15)]

    def __init__(self, sr, block):
        super().__init__(sr, block)
        self.g_prev = None

    def process(self, ctx):
        x = self.p["x"] * ctx.geom["rx"]
        y = self.p["y"] * ctx.geom["ry"]
        g = ctx.renderer.gains(x, y, self.p["spread"])
        if self.g_prev is None or self.g_prev.shape != g.shape:
            self.g_prev = g
        sig = ctx.src[self.p["source"]] * self.p["level"]
        ctx.ring += ctx.renderer.mix(sig, self.g_prev, g)
        self.g_prev = g
        ctx.objects.append(("pad", x, y, float(np.sqrt(np.mean(sig * sig)))))


ALL_EFFECTS = [OrbitDelay, Upmixer, Bloom, BandZones, Chase, FlyBy, SpatialReverb, GrainCloud, DragPad]
