"""Rig profiles: the cue library and how each cue reaches Lightkey / Resolume / Ableton."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class Cue:
    id: str
    name: str
    group: str                       # cues in the same group replace each other
    energy: int = 3                  # 1 (gentle) .. 5 (everything)
    tags: list[str] = field(default_factory=list)
    zone: str = "core"               # core = allowed in opener mode, full = headliner only
    on: list[dict] = field(default_factory=list)
    off: list[dict] = field(default_factory=list)
    hold_beats: int | None = None    # auto-release after this many beats (accents)
    exclusive: bool = True           # releasing the previous cue in the group
    pulse_beats: float | None = None  # piano cues used as strikes/pulses: let go after this many beats
    lightkey: dict | None = None     # {cue: "Name in Lightkey", page: "*"}: drive it over OSC by name

    def has(self, tag: str) -> bool:
        return tag in self.tags


@dataclass
class Profile:
    name: str
    cues: list[Cue]
    outputs: dict
    inputs: dict
    controls: dict
    phrase_bars: int = 8
    raw: dict = field(default_factory=dict)
    group_modes: dict = field(default_factory=dict)
    group_opts: dict = field(default_factory=dict)

    def replaces(self, group: str) -> bool:
        """True when the software itself turns the previous cue off when a new one in the group
        comes on (Lightkey toggle groups): then the assistant must NOT release the old one, or the
        toggle would turn it back on."""
        return bool(self.group_opts.get(group, {}).get("replaces", False))

    def release_style(self, group: str) -> str | None:
        """'toggle' (press it again to turn it off) or 'note_off' (piano: let go)."""
        return self.group_opts.get(group, {}).get("release")

    def group_mode(self, group: str) -> str:
        """look: something is always up (colour, base dimmer, background)
        layer: only up when a cue fits the moment, otherwise released (chases, big looks, FX)
        accent: fired for moments by tag (blinders, blackout, strobe)
        manual: never touched by the assistant (camera)"""
        if group in self.group_modes:
            return self.group_modes[group]
        return "accent" if group == "accent" else "look"

    def cue(self, cue_id: str) -> Cue | None:
        return next((c for c in self.cues if c.id == cue_id), None)

    def groups(self) -> list[str]:
        seen = []
        for c in self.cues:
            if c.group not in seen:
                seen.append(c.group)
        return seen

    def match_input(self, msg: dict) -> Cue | None:
        """Which cue a person just fired from their controller (co-pilot)."""
        for c in self.cues:
            for a in c.on:
                m = a.get("midi")
                if not m:
                    continue
                if "note" in m and msg.get("type") == "note_on" and msg.get("note") == m["note"] \
                        and msg.get("channel") == m.get("ch", 1) - 1:
                    return c
                if "cc" in m and msg.get("type") == "control_change" and msg.get("control") == m["cc"] \
                        and msg.get("channel") == m.get("ch", 1) - 1:
                    return c
        return None


class _Loader(yaml.SafeLoader):
    """YAML 1.1 reads `on:`/`off:`/`yes`/`no` as booleans; cue files need `on:` and `off:` as keys."""


_Loader.yaml_implicit_resolvers = {
    k: [(tag, rx) for tag, rx in v if tag != "tag:yaml.org,2002:bool"]
    for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver(
    "tag:yaml.org,2002:bool",
    re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
    list("tTfF"),
)


def load_profile(path: str | Path) -> Profile:
    data = yaml.load(Path(path).read_text(), Loader=_Loader)
    cues = []
    for c in data.get("cues", []):
        cues.append(Cue(
            id=str(c["id"]), name=c.get("name", c["id"]), group=c.get("group", "looks"),
            energy=int(c.get("energy", 3)), tags=list(c.get("tags", [])),
            zone=c.get("zone", "core"), on=list(c.get("on", [])), off=list(c.get("off", [])),
            hold_beats=c.get("hold_beats"), exclusive=bool(c.get("exclusive", True)),
            pulse_beats=c.get("pulse_beats"), lightkey=c.get("lightkey"),
        ))
    return Profile(
        name=data.get("name", Path(path).stem), cues=cues,
        outputs=data.get("outputs", {}), inputs=data.get("inputs", {}),
        controls=data.get("controls", {}), phrase_bars=int(data.get("phrase_bars", 8)),
        raw=data,
        group_modes={g: (v.get("mode", "look") if isinstance(v, dict) else str(v))
                     for g, v in (data.get("groups") or {}).items()},
        group_opts={g: v for g, v in (data.get("groups") or {}).items() if isinstance(v, dict)},
    )
