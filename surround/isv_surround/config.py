"""Speaker layout and settings: defaults for the current ISV rig, plus load/save.

Coordinates are metres. Origin = middle of the dance floor. +y points at the
stage (front), +x to the right when facing the stage, z is height."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

ROLES = ("main", "sub", "ring", "far")

DEFAULT_LAYOUT = {
    "name": "ISV rig: 2x K12.2, 3x K10.2, 2 subs, 2 Rokit",
    "speed_of_sound": 343.0,
    "precedence_ms": 10.0,
    "align_mode": "tower",  # tower | reference
    "reference": [0.0, 0.0, 1.7],
    "ring_level_db": -4.0,
    "far_level_db": 0.0,
    "lf_split": "off",  # off | kick_mains
    "sub_lowpass_hz": 0,  # 0 = leave it to the subs' own crossover
    "ring_highpass_hz": 100,
    "audience": [[-6.0, -6.0], [6.0, 5.0]],
    "inputs": {"master": [1, 2], "send": [3, 4], "mic": 5},
    "speakers": [
        {"id": "mainL", "name": "K12.2 Left", "model": "K12.2", "role": "main", "side": "L", "out": 1,
         "pos": [-4.0, 6.0, 2.5], "render": True},
        {"id": "mainR", "name": "K12.2 Right", "model": "K12.2", "role": "main", "side": "R", "out": 2,
         "pos": [4.0, 6.0, 2.5], "render": True},
        {"id": "subs", "name": "Subs (both, linked)", "model": "Sub", "role": "sub", "out": 3,
         "pos": [0.0, 6.0, 0.3], "render": False},
        {"id": "rearL", "name": "K10.2 Rear Left", "model": "K10.2", "role": "ring", "out": 4,
         "pos": [-4.5, -6.5, 2.5], "render": True},
        {"id": "rearR", "name": "K10.2 Rear Right", "model": "K10.2", "role": "ring", "out": 5,
         "pos": [4.5, -6.5, 2.5], "render": True},
        {"id": "far", "name": "K10.2 Far (ridge)", "model": "K10.2", "role": "far", "out": 6,
         "pos": [0.0, -35.0, 8.0], "render": False},
        {"id": "sideL", "name": "Rokit Side Left", "model": "Rokit", "role": "ring", "out": 7,
         "pos": [-7.0, 0.0, 2.0], "render": True},
        {"id": "sideR", "name": "Rokit Side Right", "model": "Rokit", "role": "ring", "out": 8,
         "pos": [7.0, 0.0, 2.0], "render": True},
    ],
}

DEFAULT_SETTINGS = {
    "lightsync": {
        "osc_targets": [{"name": "Lightkey", "host": "127.0.0.1", "port": 21600, "on": True},
                        {"name": "Resolume", "host": "127.0.0.1", "port": 7000, "on": False},
                        {"name": "LD/VJ Assistant", "host": "127.0.0.1", "port": 9200, "on": False}],
        "osc_listen_port": 9100,
        "midi_out": "ISV Surround",
        "midi_in": "",
        "send_objects": True,
    },
    "tempo": {"source": "auto", "bpm": 126.0},
    "automation": {"on_drop": ["flyby"], "on_breakdown": ["reverb.grow"]},
    "params": {},
}


def data_dir() -> Path:
    d = Path(os.environ.get("ISV_SURROUND_DATA", Path.home() / ".isv_surround"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def validate_layout(layout: dict) -> dict:
    lay = copy.deepcopy(DEFAULT_LAYOUT)
    lay.update({k: v for k, v in layout.items() if k != "speakers"})
    speakers = layout.get("speakers", DEFAULT_LAYOUT["speakers"])
    clean = []
    seen = set()
    for i, s in enumerate(speakers):
        sp = {"id": s.get("id") or f"spk{i+1}", "name": s.get("name", f"Speaker {i+1}"),
              "model": s.get("model", ""), "role": s.get("role", "ring"),
              "out": int(s.get("out", i + 1)), "pos": [float(v) for v in (list(s.get("pos", [0, 0, 2])) + [2.0])[:3]],
              "render": bool(s.get("render", s.get("role", "ring") in ("main", "ring"))),
              "side": s.get("side", ""), "gain_trim_db": float(s.get("gain_trim_db", 0.0)),
              "delay_trim_ms": float(s.get("delay_trim_ms", 0.0)), "polarity": -1 if s.get("polarity", 1) == -1 else 1,
              "mute": bool(s.get("mute", False))}
        if sp["role"] not in ROLES:
            raise ValueError(f"speaker {sp['id']}: role must be one of {ROLES}")
        if sp["id"] in seen:
            raise ValueError(f"duplicate speaker id {sp['id']}")
        seen.add(sp["id"])
        clean.append(sp)
    lay["speakers"] = clean
    return lay


def load_json(path: Path, default: dict) -> dict:
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return copy.deepcopy(default)


def save_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    tmp.replace(path)


def load_layout() -> dict:
    return validate_layout(load_json(data_dir() / "layout.json", DEFAULT_LAYOUT))


def save_layout(layout: dict) -> None:
    save_json(data_dir() / "layout.json", layout)


def load_settings() -> dict:
    s = copy.deepcopy(DEFAULT_SETTINGS)
    user = load_json(data_dir() / "settings.json", {})
    for k, v in user.items():
        if isinstance(v, dict) and isinstance(s.get(k), dict):
            s[k].update(v)
        else:
            s[k] = v
    return s


def save_settings(settings: dict) -> None:
    save_json(data_dir() / "settings.json", settings)
