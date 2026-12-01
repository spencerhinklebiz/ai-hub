"""Two-way connections: OSC into the assistant, status out, Resolume's API, Lightkey feedback,
and saving the assignments you make on the Setup tab.

OSC commands the assistant listens for (default UDP 9000):
  /ldvj/drop_now  /ldvj/build_now  /ldvj/drop_next  /ldvj/drop_in <bars>  /ldvj/size <1-5>
  /ldvj/one  /ldvj/phrase  /ldvj/one_earlier  /ldvj/one_later  /ldvj/nudge <ms>  /ldvj/resync
  /ldvj/tap  /ldvj/bpm <bpm>  /ldvj/new_song  /ldvj/bigger  /ldvj/smaller  /ldvj/hold
  /ldvj/blackout <0|1>  /ldvj/cull  /ldvj/all_off  /ldvj/mode <opener|headliner|copilot|off>  /ldvj/fire <cue id>
Status it sends (if outputs.osc.status is set), every beat:
  /ldvj/status/bpm f, /ldvj/status/position s ("8.4"), /ldvj/status/section s,
  /ldvj/status/countdown s ("3.4", "" when none), /ldvj/status/song s ("song 2 · A min")
"""
from __future__ import annotations

import json
import logging
import threading
import urllib.request
from pathlib import Path

import yaml

log = logging.getLogger("ldvj.connect")

# ---------------------------------------------------------------- OSC in
OSC_COMMANDS = {
    "drop_now": lambda a: {"cmd": "drop_now"},
    "build_now": lambda a: {"cmd": "build_now"},
    "drop_next": lambda a: {"cmd": "drop_next"},
    "drop_in": lambda a: {"cmd": "drop", "bars": int(a[0]) if a else 8},
    "size": lambda a: {"cmd": "drop_size", "size": int(a[0]) if a else None},
    "one": lambda a: {"cmd": "downbeat"},
    "phrase": lambda a: {"cmd": "phrase"},
    "one_earlier": lambda a: {"cmd": "one_earlier"},
    "one_later": lambda a: {"cmd": "one_later"},
    "nudge": lambda a: {"cmd": "nudge_ms", "ms": float(a[0]) if a else 5.0},
    "resync": lambda a: {"cmd": "resync"},
    "tap": lambda a: {"cmd": "tap"},
    "bpm": lambda a: {"cmd": "bpm", "bpm": float(a[0])},
    "new_song": lambda a: {"cmd": "new_song"},
    "bigger": lambda a: {"cmd": "bigger"},
    "smaller": lambda a: {"cmd": "smaller"},
    "hold": lambda a: {"cmd": "hold"},
    "blackout": lambda a: {"cmd": "blackout", **({"on": bool(a[0])} if a else {})},
    "cull": lambda a: {"cmd": "cull"},
    "all_off": lambda a: {"cmd": "all_off"},
    "record": lambda a: {"cmd": "record", **({"on": bool(a[0])} if a else {})},
    "mode": lambda a: {"cmd": "mode", "mode": str(a[0])},
    "fire": lambda a: {"cmd": "fire", "cue": str(a[0])},
}


def osc_to_command(address: str, args: list) -> dict | None:
    """'/ldvj/drop_in', [4] -> {'cmd': 'drop', 'bars': 4}. Unknown addresses -> None."""
    parts = [p for p in address.split("/") if p]
    if len(parts) != 2 or parts[0] != "ldvj" or parts[1] not in OSC_COMMANDS:
        return None
    try:
        return OSC_COMMANDS[parts[1]](list(args))
    except (ValueError, IndexError, TypeError):
        return None


class OscInput:
    """Listens for /ldvj/... on UDP and hands each command to `handle`."""

    def __init__(self, port: int, handle, host: str = "0.0.0.0"):
        self.port = port
        self.status = "off"
        self.server = None
        try:
            from pythonosc.dispatcher import Dispatcher
            from pythonosc.osc_server import ThreadingOSCUDPServer

            def on_any(address, *args):
                c = osc_to_command(address, list(args))
                if c is not None:
                    handle(c)

            d = Dispatcher()
            d.set_default_handler(on_any)
            self.server = ThreadingOSCUDPServer((host, port), d)
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
            self.status = f"listening on UDP {port}"
        except Exception as e:  # port in use, no python-osc
            self.status = f"unavailable ({e})"

    def close(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()


# ------------------------------------------------------------- Resolume API
def _val(x):
    """Resolume wraps most values as {"value": ...}."""
    return x.get("value") if isinstance(x, dict) else x


def is_connected(clip: dict) -> bool:
    v = _val(clip.get("connected"))
    if isinstance(v, (int, float)):
        return v >= 3                                  # 3 connected, 4 connected + previewing
    return isinstance(v, str) and v.lower().startswith("connected")


def parse_composition(comp: dict) -> list[dict]:
    """Layers (1-based index, name) with their clips (index, name, connected), from GET /composition."""
    layers = []
    for li, layer in enumerate(comp.get("layers") or [], start=1):
        clips = []
        for ci, clip in enumerate(layer.get("clips") or [], start=1):
            name = _val(clip.get("name")) or ""
            empty = _val(clip.get("connected")) in ("Empty", 0) or not name
            clips.append({"index": ci, "name": name, "connected": is_connected(clip), "empty": empty})
        layers.append({"index": li, "name": _val(layer.get("name")) or f"Layer {li}", "clips": clips})
    return layers


class ResolumeAPI:
    def __init__(self, host: str = "127.0.0.1", port: int = 8080):
        self.base = f"http://{host}:{port}/api/v1"

    def composition(self, timeout: float = 2.0) -> dict:
        with urllib.request.urlopen(f"{self.base}/composition", timeout=timeout) as r:
            return json.loads(r.read())

    def layers(self) -> list[dict]:
        return parse_composition(self.composition())


def playing_now(layers: list[dict]) -> dict[int, str]:
    """{layer index: name of the clip that's connected}."""
    out = {}
    for layer in layers:
        for c in layer["clips"]:
            if c["connected"]:
                out[layer["index"]] = c["name"]
    return out


# ----------------------------------------------------------- Lightkey feedback
class FeedbackState:
    """What Lightkey says is lit, from its MIDI feedback (if it sends any to our port)."""

    def __init__(self, profile):
        self.by_note = {}
        for c in profile.cues:
            for a in c.on:
                m = a.get("midi")
                if m and "note" in m:
                    self.by_note[(int(m.get("ch", 1)) - 1, int(m["note"]))] = c.id
        self.lit: dict[str, bool] = {}
        self.seen = False

    def handle(self, msg: dict) -> tuple[str, bool] | None:
        t = msg.get("type")
        if t not in ("note_on", "note_off"):
            return None
        cue_id = self.by_note.get((msg.get("channel"), msg.get("note")))
        if cue_id is None:
            return None
        on = t == "note_on" and msg.get("velocity", 0) > 0
        self.lit[cue_id] = on
        self.seen = True
        return cue_id, on


# ------------------------------------------------------ saving assignments
def save_assignments(profile_path: Path, out_path: Path, lightkey: dict[str, dict | None],
                     resolume_cues: list[dict] | None = None) -> Path:
    """Write the profile with the Setup tab's assignments to my-rig.yaml (your copy; updates
    never touch it). lightkey: cue id -> {"cue","page"} or None. resolume_cues replace the
    res_bg / res_top cues when given."""
    from .profile import _Loader  # keeps on:/off: as keys
    data = yaml.load(Path(profile_path).read_text(), Loader=_Loader)
    for c in data.get("cues", []):
        if c.get("id") in lightkey:
            if lightkey[c["id"]]:
                c["lightkey"] = lightkey[c["id"]]
            else:
                c.pop("lightkey", None)
    if resolume_cues is not None:
        groups = {r["group"] for r in resolume_cues}
        data["cues"] = [c for c in data.get("cues", []) if c.get("group") not in groups] + resolume_cues
    out_path = Path(out_path)
    out_path.write_text("# Your rig. Written by the Setup tab; updates never overwrite this file.\n"
                        + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=140))
    return out_path


def resolume_cues_from_layers(layers: list[dict], bg_layer: int | None, top: dict[str, int],
                              top_layer: int | None) -> list[dict]:
    """Build cues from what's really in Resolume: the background layer's clips become
    backgrounds from gentle (first) to peak (last); the top layer's chosen clips become the
    blinder / strobe blinder / blackout (piano: 1 to start, 0 to let go)."""
    cues = []
    by_index = {layer["index"]: layer for layer in layers}
    if bg_layer in by_index:
        clips = [c for c in by_index[bg_layer]["clips"] if not c["empty"]]
        n = len(clips)
        for k, c in enumerate(clips):
            e = 1 + round(4 * k / max(n - 1, 1))
            tags = (["waiting", "intro", "end", "ambient", "breakdown"] if e == 1 else
                    ["intro", "groove", "breakdown"] if e == 2 else
                    ["groove", "build"] if e == 3 else
                    ["groove", "drop"] if e == 4 else ["drop"])
            cues.append({"id": f"bg_{c['index']}", "name": f"BG: {c['name']}", "group": "res_bg", "energy": e,
                         "zone": "core" if e < 5 else "full", "tags": tags,
                         "on": [{"osc": {"target": "resolume", "args": [1],
                                         "address": f"/composition/layers/{bg_layer}/clips/{c['index']}/connect"}}]})
    roles = {"blinder": ("res_blinder", ["drop_hit"], 1), "strobe": ("res_strobe", ["build_strobe"], None),
             "blackout": ("res_blackout", ["blackout", "pre_drop"], 1)}
    if top_layer in by_index:
        clips = {c["index"]: c for c in by_index[top_layer]["clips"]}
        for role, clip_index in top.items():
            if role not in roles or clip_index not in clips:
                continue
            cid, tags, hold = roles[role]
            cue = {"id": cid, "name": f"Video {role}: {clips[clip_index]['name']}", "group": "res_top", "energy": 3,
                   "zone": "core", "tags": tags, "exclusive": False,
                   "on": [{"osc": {"target": "resolume", "args": [1], "off_args": [0],
                                   "address": f"/composition/layers/{top_layer}/clips/{clip_index}/connect"}}]}
            if hold:
                cue["hold_beats"] = hold
            cues.append(cue)
    return cues


# ------------------------------------------------------ matching cue names
import difflib  # noqa: E402
import re  # noqa: E402

_SYN = {"colour": "color", "baseline": "base", "base": "base", "party": "party", "movement": "move",
        "movers": "mover", "washes": "wash", "floods": "flood", "blinders": "blinder", "strike": "hit"}


def _tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower().replace("_", " "))
    return [_SYN.get(w, w.rstrip("s") if len(w) > 3 else w) for w in words]


def match_names(cues: list[dict], candidates: list) -> dict[str, dict]:
    """Pair the assistant's Lightkey cues with names from your show (pasted, read from the
    project, or read off a screenshot). cues: [{id, name, group, lightkey}]. A candidate is a
    name (or OSC address), or {"name", "context", "truncated"}: context is the frame it sits in
    (helps pick the right one, never becomes part of the name); truncated means the screenshot
    cut it off, so it only has to match the start. Returns {cue id: {"name", "score", ...}} for
    the best one-to-one pairs. Groups help: a 'Stage' cue prefers names with 'stage' in them."""
    cand = []
    for c in candidates:
        info = c if isinstance(c, dict) else {"name": c}
        raw = (info.get("name") or "").strip()
        if not raw:
            continue
        p = None
        if raw.startswith("/"):
            from .outputs import parse_lightkey_address
            p = parse_lightkey_address(raw)
        cand.append({"raw": raw, "name": (p or {}).get("cue") or (p or {}).get("palette") or raw,
                     "context": info.get("context") or "", "truncated": bool(info.get("truncated"))})
    scores = []
    for q in cues:
        lk = (q.get("lightkey") or "").lower()
        target = " ".join([q.get("lightkey") or "", q["name"], q["group"].replace("lk_", "")])
        tq = set(_tokens(target))
        for j, c in enumerate(cand):
            tc = set(_tokens(c["name"]))
            if not tc:
                continue
            overlap = len(tq & tc) / len(tc)
            ratio = difflib.SequenceMatcher(None, " ".join(sorted(tq)), " ".join(sorted(tc))).ratio()
            name = c["name"].lower()
            exact = 1.0 if lk == name or (c["truncated"] and lk and lk.startswith(name)) else 0.0
            sc = 0.65 * overlap + 0.35 * ratio
            if c["context"] and tq & set(_tokens(c["context"])):
                sc += 0.1           # it sits in a frame that sounds like this cue's group
            scores.append((max(exact, min(sc, 0.99)), q["id"], j))
    scores.sort(reverse=True)
    out, used_q, used_c = {}, set(), set()
    for sc, qid, j in scores:
        # a cut-off name has less to go on: it needs to fit clearly, or it's left for you
        if qid in used_q or j in used_c or sc < (0.65 if cand[j]["truncated"] else 0.45):
            continue
        used_q.add(qid)
        used_c.add(j)
        m = {"name": cand[j]["raw"], "score": round(sc, 2)}
        if cand[j]["truncated"]:
            m["truncated"] = True
        if cand[j]["context"]:
            m["frame"] = cand[j]["context"]
        out[qid] = m
    return out


def names_from_lightkey_project(data: bytes) -> list[str]:
    """Best-effort: candidate cue names from a .lightkeyproj file (an NSKeyedArchiver plist).
    Lightkey doesn't document the format, so this returns the human-looking strings in it for
    you (and the matcher) to choose from; nothing is assumed about where cues live."""
    import plistlib
    try:
        root = plistlib.loads(data)
    except Exception:
        return []
    objs = root.get("$objects") if isinstance(root, dict) else None
    strings = [o for o in (objs or []) if isinstance(o, str)]
    keep, seen = [], set()
    for s in strings:
        t = s.strip()
        if not (1 < len(t) <= 40) or t in seen:
            continue
        if t.startswith(("NS", "LX", "$", "/", "file:")) or re.fullmatch(r"[0-9A-F-]{16,}", t):
            continue
        if not re.search(r"[A-Za-z]", t) or "." in t and " " not in t:
            continue
        seen.add(t)
        keep.append(t)
    return keep
