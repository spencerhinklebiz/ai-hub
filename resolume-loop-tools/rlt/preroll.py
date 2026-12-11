"""Autopilot Early: start each clip's Autopilot move early by the layer's fade time, so the
fade finishes as the outgoing clip ends (instead of starting there and catching the outgoing
clip as it jumps back to its first frame).

It watches Resolume through its webserver (Preferences > Webserver, port 8080):
- which clip is playing on each layer, its position and length,
- the layer's transition (fade) time,
- the clip's (or layer's) Autopilot setting: Next, Previous, Random, First, Last or Off.

When the time left in the playing clip reaches the fade time (plus a small margin), it connects
the clip Autopilot would have picked. Resolume's own Autopilot can stay on: the early trigger
replaces the clip before it ends, so Resolume's version never fires; if this tool ever misses,
Resolume's still does.

Time left is measured from how fast the position actually moves, so it holds when a clip's
speed is changed or when the position is not in seconds.
"""
from __future__ import annotations

import json
import random
import socket
import struct
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

ACTIONS = ("next", "previous", "random", "first", "last")


# ------------------------------------------------------------------ reading the JSON
def val(x):
    """Resolume wraps most values as {"value": ...}; unwrap either form."""
    return x.get("value") if isinstance(x, dict) else x


def is_connected(clip: dict) -> bool:
    v = val(clip.get("connected"))
    if isinstance(v, (int, float)):
        return v >= 3
    return isinstance(v, str) and v.lower().startswith("connected")


def is_empty(clip: dict) -> bool:
    v = val(clip.get("connected"))
    if v in ("Empty", 0):
        return True
    return v is None and not (val(clip.get("name")) or "").strip()


def position(clip: dict) -> tuple[float, float, float] | None:
    """(value, min, max) of the clip's transport position."""
    tr = clip.get("transport") or {}
    p = tr.get("position") if isinstance(tr, dict) else None
    if not isinstance(p, dict) or "value" not in p:
        return None
    try:
        v = float(p["value"])
        lo = float(p.get("min", 0.0))
        hi = float(p.get("max", 1.0))
    except (TypeError, ValueError):
        return None
    return (v, lo, hi) if hi > lo else None


def play_direction(clip: dict) -> int:
    tr = clip.get("transport") or {}
    d = val((tr.get("controls") or {}).get("playdirection")) if isinstance(tr, dict) else None
    if isinstance(d, str):
        if d.strip() in ("<", "Backward", "backward", "<<"):
            return -1
        if d.strip() in ("||", "Pause", "pause", "Paused"):
            return 0
    return 1


def _walk_autopilot(obj, inside=False):
    """Yield string values found under any key that mentions autopilot."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            hit = inside or "autopilot" in str(k).lower()
            if hit and isinstance(v, dict) and isinstance(v.get("value"), str):
                yield str(k), v["value"]
            elif hit and isinstance(v, str):
                yield str(k), v
            yield from _walk_autopilot(v, hit)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_autopilot(v, inside)


def autopilot_action(obj: dict) -> str | None:
    """'next' | 'previous' | 'random' | 'first' | 'last' | 'off', or None if the JSON has no
    Autopilot setting we recognise."""
    found = None
    for _key, v in _walk_autopilot(obj):
        s = v.strip().lower()
        for a in ACTIONS:
            if a in s:
                return a
        if s in ("off", "none", "disabled"):
            found = "off"
    return found


def fade_seconds(layer: dict) -> float | None:
    tr = layer.get("transition") or {}
    d = tr.get("duration") if isinstance(tr, dict) else None
    try:
        return float(val(d)) if d is not None else None
    except (TypeError, ValueError):
        return None


def pick_target(clips: list[dict], current: int, action: str, rng=random) -> int | None:
    """Index (0-based) of the clip Autopilot would connect next."""
    filled = [i for i, c in enumerate(clips) if not is_empty(c)]
    if not filled:
        return None
    if action == "first":
        return filled[0]
    if action == "last":
        return filled[-1]
    if action == "random":
        others = [i for i in filled if i != current]
        return rng.choice(others) if others else current
    step = 1 if action == "next" else -1
    n = len(clips)
    for k in range(1, n + 1):
        i = (current + step * k) % n
        if i in filled:
            return i
    return None


# ------------------------------------------------------------------ talking to Resolume
def osc_message(address: str, *args) -> bytes:
    def pad(b: bytes) -> bytes:
        return b + b"\0" * (4 - len(b) % 4)
    tags, data = ",", b""
    for a in args:
        if isinstance(a, float):
            tags += "f"; data += struct.pack(">f", a)
        else:
            tags += "i"; data += struct.pack(">i", int(a))
    return pad(address.encode()) + pad(tags.encode()) + data


class Resolume:
    def __init__(self, host="127.0.0.1", port=8080, osc_port=7000, timeout=1.0):
        self.host, self.base, self.osc_port, self.timeout = host, f"http://{host}:{port}/api/v1", osc_port, timeout
        self.trigger_via = "rest"

    def get(self, path: str):
        with urllib.request.urlopen(self.base + path, timeout=self.timeout) as r:
            return json.loads(r.read())

    def composition(self) -> dict:
        return self.get("/composition")

    def layer(self, index: int) -> dict:
        return self.get(f"/composition/layers/{index}")

    def connect(self, layer: int, clip: int) -> str:
        """Connect clip (1-based) on layer (1-based). REST first, OSC if REST refuses."""
        if self.trigger_via == "rest":
            try:
                req = urllib.request.Request(f"{self.base}/composition/layers/{layer}/clips/{clip}/connect",
                                             data=b"", method="POST")
                with urllib.request.urlopen(req, timeout=self.timeout):
                    return "rest"
            except urllib.error.HTTPError as e:
                if e.code not in (404, 405, 501):
                    raise
                self.trigger_via = "osc"
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(osc_message(f"/composition/layers/{layer}/clips/{clip}/connect", 1), (self.host, self.osc_port))
        return "osc"


# ------------------------------------------------------------------ the watcher
@dataclass
class LayerState:
    clip: int | None = None                  # 0-based index of the playing clip
    samples: list = field(default_factory=list)   # (wall time, position value)
    fired: bool = False
    warned_short: bool = False


@dataclass
class Config:
    layers: list[int] | None = None          # 1-based; None = every layer
    margin: float = 0.12                     # seconds added to the fade, for polling and network delay
    poll: float = 0.05
    fade: float | None = None                # override the layer's fade time (seconds)
    fallback_action: str | None = None       # used where Resolume doesn't report an Autopilot setting
    dry_run: bool = False


class Watcher:
    def __init__(self, api: Resolume, cfg: Config, log=print, clock=time.monotonic, rng=random):
        self.api, self.cfg, self.log, self.clock, self.rng = api, cfg, log, clock, rng
        self.state: dict[int, LayerState] = {}
        self.fired: list[tuple[float, int, int]] = []    # (time, layer, clip) 1-based
        self._said: set = set()

    def _once(self, key, msg):
        if key not in self._said:
            self._said.add(key)
            self.log(msg)

    def layer_indices(self) -> list[int]:
        if self.cfg.layers:
            return self.cfg.layers
        return list(range(1, len(self.api.composition().get("layers") or []) + 1))

    def step(self, li: int, layer: dict) -> None:
        now = self.clock()
        clips = layer.get("clips") or []
        st = self.state.setdefault(li, LayerState())
        playing = next((i for i, c in enumerate(clips) if is_connected(c)), None)
        if playing != st.clip:
            st.clip, st.samples, st.fired, st.warned_short = playing, [], False, False
        if playing is None:
            return
        clip = clips[playing]
        pos = position(clip)
        if pos is None:
            self._once(("nopos", li), f"layer {li}: Resolume didn't report a clip position; skipping this layer")
            return
        v, lo, hi = pos
        direction = play_direction(clip)
        if st.samples and (v - st.samples[-1][1]) * (direction or 1) < -0.25 * (hi - lo):
            st.samples, st.fired = [], False            # it looped round: a fresh pass
        st.samples.append((now, v))
        st.samples = [s for s in st.samples if now - s[0] <= 0.6]
        if st.fired or direction == 0 or len(st.samples) < 3 or now - st.samples[0][0] < 0.15:
            return
        t0, v0 = st.samples[0]
        rate = (v - v0) / (now - t0)                     # position units per second
        if rate * direction <= 0:
            return
        left = ((hi - v) if direction > 0 else (v - lo)) / abs(rate)
        length = (hi - lo) / abs(rate)

        action = autopilot_action(clip)
        if action is None:
            action = autopilot_action({k: x for k, x in layer.items() if k != "clips"})
        if action is None:
            action = self.cfg.fallback_action
            self._once(("noap", li), f"layer {li}: no Autopilot setting reported by Resolume; "
                       + (f"using {action}" if action else "leaving this layer alone (use --action to set one)"))
        if not action or action == "off":
            return
        fade = self.cfg.fade if self.cfg.fade is not None else fade_seconds(layer)
        if fade is None:
            self._once(("nofade", li), f"layer {li}: no fade time reported; use --fade")
            return
        lead = fade + self.cfg.margin + self.cfg.poll / 2
        if lead > 0.6 * length:
            lead = 0.6 * length
            if not st.warned_short:
                st.warned_short = True
                self.log(f"layer {li}: clip {playing + 1} ({length:.1f}s) is shorter than its fade; starting the move early anyway")
        if left > lead:
            return
        target = pick_target(clips, playing, action, self.rng)
        if target is None or target == playing:
            return
        st.fired = True
        name = val(clips[target].get("name")) or f"clip {target + 1}"
        self.log(f"layer {li}: {left:.2f}s left in clip {playing + 1}, fade {fade:.2f}s -> "
                 f"{action} -> clip {target + 1} ({name})" + (" [dry run]" if self.cfg.dry_run else ""))
        self.fired.append((now, li, target + 1))
        if not self.cfg.dry_run:
            self.api.connect(li, target + 1)

    def run(self, until=None) -> None:
        layers = self.layer_indices()
        self.log(f"watching layer(s) {', '.join(map(str, layers))}. Ctrl+C to stop.")
        use_layer_endpoint = True
        while until is None or self.clock() < until:
            t = self.clock()
            try:
                if use_layer_endpoint:
                    try:
                        data = {li: self.api.layer(li) for li in layers}
                    except urllib.error.HTTPError:
                        use_layer_endpoint = False
                        continue
                else:
                    comp = self.api.composition().get("layers") or []
                    data = {li: comp[li - 1] for li in layers if li - 1 < len(comp)}
                for li, layer in data.items():
                    self.step(li, layer)
            except (urllib.error.URLError, ConnectionError, socket.timeout, TimeoutError) as e:
                self._once(("down", str(e)), f"can't reach Resolume ({e}). Is Preferences > Webserver on? Retrying...")
                time.sleep(1.0)
                continue
            self._said = {k for k in self._said if k[0] != "down"}
            time.sleep(max(0.0, self.cfg.poll - (self.clock() - t)))


# ------------------------------------------------------------------ probe
def probe(api: Resolume) -> str:
    """A readable summary of what the webserver reports, to confirm the field names on a rig."""
    comp = api.composition()
    lines = []
    for li, layer in enumerate(comp.get("layers") or [], start=1):
        lines.append(f"Layer {li}: {val(layer.get('name'))!r}  fade={fade_seconds(layer)}  "
                     f"layer autopilot={autopilot_action({k: x for k, x in layer.items() if k != 'clips'})}")
        for ci, clip in enumerate(layer.get("clips") or [], start=1):
            if is_empty(clip):
                continue
            lines.append(f"   clip {ci}: {val(clip.get('name'))!r}  connected={val(clip.get('connected'))!r}  "
                         f"position={position(clip)}  direction={play_direction(clip)}  "
                         f"autopilot={autopilot_action(clip)}  "
                         f"autopilot keys={sorted({k for k, _ in _walk_autopilot(clip)})}")
    return "\n".join(lines)
