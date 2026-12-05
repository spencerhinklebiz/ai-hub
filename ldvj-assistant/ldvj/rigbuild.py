"""Build the Lightkey side of the rig from how YOU laid out your cues.

The screenshot reader gives frames (Lightkey's boxes on the Live view) and the cue names in
each. This works out what every cue is for from its name and its frame: a baseline or a party
look, a colour, a chase, a mover movement or position, a blinder hit, a blackout. It then makes
one group per frame (or per kind of cue, when a frame mixes them), with exactly the cues you
have: no made-up extras and nothing of yours left out. You review it on the Setup tab, change
anything it got wrong, and save it as profiles/my-rig.yaml.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

# how each kind of group is driven (see profiles/default.yaml)
LOOK, LAYER, ACCENT, MANUAL = "look", "layer", "accent", "manual"

CALM = ["waiting", "intro", "end", "ambient", "breakdown", "groove"]
TAGS_BY_ENERGY = {
    1: CALM,
    2: ["intro", "breakdown", "groove"],
    3: ["groove", "build", "drop"],
    4: ["groove", "drop"],
    5: ["drop"],
}

# frame kinds, from the frame's title (and, failing that, from what's in it)
FRAME_KINDS = [
    ("color", r"colou?r|palette|hue"),
    ("mover_fx", r"mover ?fx|mover effects?|movements?|positions?|pan|tilt"),
    ("global", r"global|master|accents?|hits?|specials? ?fx"),
    ("effects", r"effects?|fx|chases?|sequences?"),
    ("blinders", r"blinders?|audience"),
    ("movers", r"movers?|moving|spots?|beams?|heads?"),
    ("strobe", r"strobes?"),
    ("dimmer", r"stage|floods?|washes|wash|pars?|front|back|side|truss|uplights?|tubes?|bars?|lights?"),
]
# frames whose base look is always up; everything else is a layer that comes in with the energy
LOOK_FRAMES = re.compile(r"stage|wash", re.I)

COOL = re.compile(r"blue|purple|violet|cyan|teal|green|ice|uv|indigo|deep|ocean", re.I)
WARM = re.compile(r"red|orange|amber|warm|yellow|gold|pink|magenta|fire|sunset", re.I)


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return s or "cue"


def _num(name: str) -> int:
    """Trailing number in a name: 'Party 3' -> 3, 'Chase1' -> 1, 'Party' -> 1 (0 stays 0)."""
    m = re.search(r"(\d+)\s*$", name.strip())
    return int(m.group(1)) if m else 1


def frame_kind(title: str, names: list[str]) -> str:
    t = (title or "").lower()
    for kind, rx in FRAME_KINDS:
        if re.search(rx, t):
            return kind
    joined = " ".join(names).lower()
    for kind, rx in (("color", r"colou?r|red|blue|white|amber"), ("effects", r"chase"),
                     ("mover_fx", r"flyover|position|sweep|fan"), ("global", r"blackout|blinders\d")):
        if re.search(rx, joined):
            return kind
    return "dimmer"


def cue_role(name: str, kind: str) -> dict:
    """What one cue is for: its role (which sub-group it goes in), energy 1-5 and tags."""
    n = name.lower()
    # ---- one-shot moments: blackouts, blinders, strobes, hits
    if re.search(r"black ?out", n):
        if "drama" in n or "pre" in n:
            return {"role": "accent", "energy": 3 + min(_num(name), 2), "tags": ["pre_drop"], "hold_beats": 1}
        return {"role": "accent", "energy": 4, "tags": ["blackout"], "hold_beats": 1}
    if re.search(r"strobe", n) and kind != "color":
        return {"role": "accent", "energy": 3, "tags": ["build_strobe"]}
    if kind == "global" and re.search(r"blinders?\s*\d", n):
        k = _num(name)                                      # Blinders0..3: small to big
        return {"role": "accent", "energy": min(5, 2 + max(k, 1)), "tags": ["drop_hit"], "hold_beats": 1}
    if kind == "global" and re.search(r"left|right|special|hit|stab|strike", n):
        return {"role": "hit", "energy": 3, "tags": ["strike"], "pulse_beats": 0.5}
    if re.search(r"\bpulse\b", n):
        return {"role": "hit", "energy": 3, "tags": ["pulse"], "pulse_beats": 0.5}
    if re.search(r"strike|\bhit\b", n):
        return {"role": "hit", "energy": 3, "tags": ["strike"], "pulse_beats": 0.5}
    # ---- big global looks / chases for drops
    if re.search(r"global|trip|big|peak|all ?on", n) and kind in ("effects", "global"):
        return {"role": "big", "energy": 4, "tags": ["drop"]}
    # ---- chases
    if re.search(r"chase|sequence|run|wave|ripple", n) and kind != "mover_fx":
        return {"role": "chase", "energy": 3, "tags": ["groove", "build", "drop"]}
    # ---- movers: positions are calm, movements bring motion
    if re.search(r"position|pos\b|home|straight|inside|centre|center|\bup\b", n) and kind in ("mover_fx", "movers"):
        return {"role": "position", "energy": 1, "tags": CALM}
    if re.search(r"flyover|sweep|\bfan\b|circle|ballyhoo|\bmoves?\b|movement|tilt|\bpan\b|figure", n) and kind in ("mover_fx", "movers"):
        if kind == "movers":                                 # 'Mover-Moves' in the movers frame: its party step
            return {"role": "main", "energy": 3 + min(_num(name) - 1, 1), "tags": ["groove", "build", "drop"]}
        return {"role": "move", "energy": 2, "tags": ["intro", "breakdown", "groove"]}
    # ---- colours
    if kind == "color":
        if re.search(r"white|cto|open", n):
            return {"role": "main", "energy": 5, "tags": ["drop"]}
        if re.search(r"effect|rainbow|chase|cycle|mix|multi", n):
            return {"role": "main", "energy": 4, "tags": ["groove", "drop"]}
        e = 1 if COOL.search(n) else 3 if WARM.search(n) else 2
        e += 1 if _num(name) >= 2 else 0
        return {"role": "main", "energy": e, "tags": TAGS_BY_ENERGY[e]}
    # ---- dimmer looks: baseline vs party
    if re.search(r"base|baseline|basic|low|calm|ambient|idle|warm ?up", n):
        return {"role": "main", "energy": 1, "tags": CALM}
    if re.search(r"party|full|max|high|bright|go", n):
        return {"role": "main", "energy": 3, "tags": ["groove", "build", "drop"]}
    return {"role": "main", "energy": 2, "tags": TAGS_BY_ENERGY[2]}


def _spread(cues: list[dict], lo: int, hi: int) -> None:
    """Same-role cues that are numbered (Party, Party 2, Party 3 ...): spread them lo..hi in order."""
    if len(cues) < 2:
        return
    order = sorted(cues, key=lambda c: (_num(c["name"]), c["name"]))
    for k, c in enumerate(order):
        e = lo + round((hi - lo) * k / (len(order) - 1))
        c["energy"] = e
        c["tags"] = list(TAGS_BY_ENERGY[e]) if c["role"] != "big" else ["drop"]


SUB_GROUPS = {"position": "positions", "move": "moves", "chase": "chases", "big": "big",
              "accent": "accents", "hit": "hits"}


def _mode_for(kind: str, role: str, title: str) -> str:
    if role in ("accent", "hit"):
        return ACCENT
    if role in ("chase", "big", "move"):
        return LAYER
    if role == "position":
        return LOOK                         # a position lights nothing by itself: always have one
    if kind == "color":
        return LOOK
    if kind in ("blinders", "movers", "strobe", "effects", "mover_fx", "global"):
        return LAYER
    return LOOK if LOOK_FRAMES.search(title or "") else LAYER


def build_rig(frames: list[dict]) -> dict:
    """frames: [{title, cues: [{name, truncated}]}] -> a plan the Setup tab shows for review:
    {"groups": [{id, title, kind, mode, release, cues: [{id, name, energy, tags, ...}]}]}"""
    groups: list[dict] = []
    used_ids: set[str] = set()
    for f in frames:
        title = (f.get("title") or "").strip()
        names = [c["name"].strip() for c in f.get("cues", []) if c.get("name", "").strip()]
        if not names:
            continue
        kind = frame_kind(title, names)
        by_role: dict[str, list[dict]] = {}
        for name in names:
            r = cue_role(name, kind)
            cue = {"name": name, **r}
            by_role.setdefault(r["role"], []).append(cue)
        # numbered party looks / chases / trips ramp up in energy
        for role, cues in by_role.items():
            if role == "main" and kind != "color":
                party = [c for c in cues if c["energy"] >= 3]
                _spread(party, 3, 4)
            elif role == "chase":
                _spread(cues, 3, 4)
            elif role == "big":
                _spread(cues, 4, 5)
            elif role == "move":
                _spread(cues, 2, 4)
            elif role == "position":
                _spread(cues, 1, 2)
        base = "lk_" + slug(title or names[0])
        for role, cues in by_role.items():
            gid = base if role == "main" or len(by_role) == 1 else f"{base}_{SUB_GROUPS.get(role, role)}"
            mode = _mode_for(kind, role, title)
            if mode == LAYER and kind in ("dimmer", "blinders", "movers") and role == "main":
                for c in cues:                  # a layer's baseline comes in once the music has started
                    if c["energy"] == 1:
                        c["energy"], c["tags"] = 2, ["intro", "breakdown", "groove", "end"]
            if kind == "blinders" and role == "main":
                for c in cues:                  # blinders are bright: only up when it's going off
                    c["energy"] = 3 if re.search(r"base|basic|low", c["name"], re.I) else 4
                    c["tags"] = ["groove", "build"] if c["energy"] == 3 else ["groove", "drop"]
            for c in cues:
                cid = slug(f"{title}_{c['name']}") if title else slug(c["name"])
                while cid in used_ids:
                    cid += "_2"
                used_ids.add(cid)
                c["id"] = cid
                c["zone"] = "core" if c["energy"] <= 3 else "full"
            groups.append({"id": gid, "title": title + ("" if gid == base else f" ({SUB_GROUPS.get(role, role)})"),
                           "kind": kind, "mode": mode,
                           "release": "note_off" if mode == ACCENT else "toggle",
                           "cues": cues})
    _merge_same_ids(groups)
    groups.sort(key=_priority)
    return {"groups": groups}


# Layers come in in this order as the energy rises (the first ones are the last to go):
# floods and other dimmers, then the movers and their movement, chases, blinders, big drop looks.
_LAYER_ORDER = ["dimmer", "movers", "mover_fx", "effects", "strobe", "blinders", "global"]


def _priority(g: dict) -> tuple:
    mode_rank = {LOOK: 0, LAYER: 1, ACCENT: 2, MANUAL: 3}[g["mode"]]
    big = any(c.get("role") == "big" for c in g["cues"])
    kind_rank = _LAYER_ORDER.index(g["kind"]) if g["kind"] in _LAYER_ORDER else 0
    return (mode_rank, big, kind_rank)


def _merge_same_ids(groups: list[dict]) -> None:
    """Two frames with the same title: one group."""
    seen: dict[str, dict] = {}
    for g in list(groups):
        if g["id"] in seen:
            seen[g["id"]]["cues"] += g["cues"]
            groups.remove(g)
        else:
            seen[g["id"]] = g


def plan_to_profile(plan: dict) -> tuple[dict, list[dict]]:
    """The reviewed plan -> (groups section, cue list) for the profile file."""
    groups, cues = {}, []
    n = 0
    for g in plan["groups"]:
        mode = g.get("mode", LAYER)
        opts = {"mode": mode, "release": g.get("release") or ("note_off" if mode == ACCENT else "toggle")}
        if mode in (LOOK, LAYER) and opts["release"] == "toggle":
            opts["replaces"] = True             # one cue at a time in a Lightkey toggle group
        groups[g["id"]] = opts
        for c in g["cues"]:
            e = int(c.get("energy", 3))
            cue = {"id": c["id"], "name": c["name"], "group": g["id"], "energy": max(1, min(5, e)),
                   "zone": c.get("zone") or ("core" if e <= 3 else "full"),
                   "tags": list(c.get("tags") or TAGS_BY_ENERGY[max(1, min(5, e))]),
                   "lightkey": {"cue": c["name"]},
                   # a MIDI note too: the show is sent by name, but if you MIDI-learn these in
                   # Lightkey (Setup → Auto-learn (MIDI)), its feedback tells the assistant what YOU
                   # fire, which is how Learn mode watches you work
                   "on": [{"midi": {"note": 36 + n % 64, "ch": 1 + n // 64}}]}
            n += 1
            if mode == ACCENT:
                cue["exclusive"] = False
                if c.get("hold_beats"):
                    cue["hold_beats"] = c["hold_beats"]
                if c.get("pulse_beats"):
                    cue["pulse_beats"] = c["pulse_beats"]
            cues.append(cue)
    return groups, cues


def save_rig(plan: dict, base_profile: Path, out_path: Path) -> Path:
    """Write my-rig.yaml: your Lightkey groups and cues from the plan; everything else
    (Resolume, outputs, inputs, buttons) carried over from the profile you're using now."""
    from .profile import _Loader
    data = yaml.load(Path(base_profile).read_text(), Loader=_Loader)
    groups, cues = plan_to_profile(plan)
    old_groups = data.get("groups") or {}
    data["groups"] = {**groups, **{g: v for g, v in old_groups.items() if not g.startswith("lk_")}}
    data["cues"] = cues + [c for c in data.get("cues", []) if not str(c.get("group", "")).startswith("lk_")]
    lk = (data.setdefault("outputs", {}).get("lightkey") or {})
    lk["via"] = "osc"                           # driven by cue name: no MIDI-learn needed
    data["outputs"]["lightkey"] = lk
    out_path = Path(out_path)
    out_path.write_text("# Your rig, built from your Lightkey layout on the Setup tab. Updates never overwrite this file.\n"
                        + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=140))
    return out_path
