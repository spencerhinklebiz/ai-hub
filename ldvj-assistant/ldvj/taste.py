"""Your taste, learned by watching you run the lights.

In Learn mode (and in Co-Pilot) the assistant fires nothing of its own choosing and watches
what you do: every cue you bring up or take down, what was lit bar by bar, how long you hold
a look, whether you change on the phrase or ahead of the change, what you throw at a drop.
All of it is counted against where the music was (the section, how hot it was, how far into
the song) and kept in learned/taste.json, which updates never touch.

The director then leans on it wherever it has seen enough: which cues you prefer for a
moment, how many groups you put on party, which groups you leave out, how long a look
lasts, what's up at a drop. Old habits fade slowly (each show counts a little less than
the next one), so a year of shows keeps it current with how you work now.

It also runs its own director quietly alongside you and scores, bar by bar, how close its
choices came to yours: that score, show after show, is how you see it getting better.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEARNED = ROOT / "learned"
FADE_PER_SHOW = 0.985          # each show counts ~1.5% less than the next: half weight after ~45 shows
ENOUGH_BARS = 32               # bars of a moment it has to have watched before it trusts itself
ENOUGH_CHANGES = 6


def ebucket(energy: float) -> str:
    return "lo" if energy < 0.35 else "hi" if energy > 0.7 else "mid"


def snap_bars(bars: float) -> int:
    return min((4, 8, 16, 32), key=lambda b: abs(b - bars))


class Taste:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else LEARNED / "taste.json"
        self.d = self._empty()
        self._last_change: dict[str, int] = {}     # group -> bar of your last change in it
        self._recent_changes: list[int] = []        # bars of your recent changes
        self.session = {"bars": 0, "agree": 0.0, "scored": 0, "changes": 0}
        self.dirty = False

    @staticmethod
    def _empty() -> dict:
        return {"version": 1, "shows": 0, "bars": 0.0, "changes": 0.0,
                "group_on": {}, "party": {}, "cue_pref": {}, "look_bars": {},
                "timing": {"phrase_top": 0.0, "on_bar": 0.0, "off_bar": 0.0, "ahead": 0.0, "after": 0.0},
                "drop": {"drops": 0.0, "groups": {}}, "history": [], "songmap": {}}

    # ------------------------------------------------------------------ keeping
    def load(self) -> "Taste":
        try:
            d = json.loads(self.path.read_text())
            if d.get("version") == 1:
                base = self._empty()
                base.update(d)
                self.d = base
        except (OSError, ValueError):
            pass
        return self

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d, indent=1))
        tmp.replace(self.path)
        self.dirty = False

    def new_show(self) -> None:
        """A new show starts: older shows fade a little, so recent habits count most."""
        self._end_session()
        self.d["shows"] += 1
        f = FADE_PER_SHOW

        def fade(x):
            if isinstance(x, dict):
                return {k: fade(v) for k, v in x.items()}
            if isinstance(x, list):
                return [fade(v) for v in x]
            return x * f if isinstance(x, float) else x
        for k in ("group_on", "party", "cue_pref", "timing", "drop"):
            self.d[k] = fade(self.d[k])
        for sec, v in self.d["look_bars"].items():
            self.d["look_bars"][sec] = v[-120:]
        self.dirty = True

    def _end_session(self) -> None:
        s = self.session
        if s["scored"] >= 16:
            self.d["history"].append({"date": time.strftime("%Y-%m-%d"), "bars": s["bars"],
                                      "changes": s["changes"], "match": round(s["agree"] / s["scored"], 3)})
            del self.d["history"][:-400]
        self.session = {"bars": 0, "agree": 0.0, "scored": 0, "changes": 0}

    # ---------------------------------------------------------------- watching
    def observe_bar(self, section: str, energy: float, lit: dict, fixtures: list[str], groups: list[str]) -> None:
        """One bar of what you had up. lit: group -> cue (look/layer groups only)."""
        ctx = f"{section}:{ebucket(energy)}"
        go = self.d["group_on"].setdefault(ctx, {})
        for g in groups:
            on, tot = go.get(g, [0.0, 0.0])
            go[g] = [on + (1.0 if g in lit else 0.0), tot + 1.0]
        party = sum(1 for g in fixtures if g in lit and lit[g].energy >= 3)
        s, n = self.d["party"].get(ctx, [0.0, 0.0])
        self.d["party"][ctx] = [s + party, n + 1.0]
        self.d["bars"] += 1
        self.session["bars"] += 1
        self.dirty = True

    def observe_change(self, cue, on: bool, section: str, bar: int, beat_in_bar: int, bar_in_phrase: int,
                       grouped: bool) -> None:
        """You brought a cue up (or took it down)."""
        self.d["changes"] += 1
        self.session["changes"] += 1
        if on:
            pref = self.d["cue_pref"].setdefault(section, {})
            pref[cue.id] = pref.get(cue.id, 0.0) + 1.0
        t = self.d["timing"]
        if beat_in_bar == 0 or beat_in_bar == -1:
            t["phrase_top" if bar_in_phrase == 0 else "on_bar"] += 1.0
        else:
            t["off_bar"] += 1.0
        if grouped:
            last = self._last_change.get(cue.group)
            if last is not None and 2 <= bar - last <= 64:
                self.d["look_bars"].setdefault(section, []).append(bar - last)
            self._last_change[cue.group] = bar
        self._recent_changes.append(bar)
        del self._recent_changes[:-64]
        self.dirty = True

    def observe_section_change(self, bar: int) -> None:
        """The music changed section at this bar: did you get there ahead of it, or after?"""
        before = any(bar - 2 <= b < bar for b in self._recent_changes)
        after = any(bar <= b <= bar + 1 for b in self._recent_changes)
        if before:
            self.d["timing"]["ahead"] += 1.0
        elif after:
            self.d["timing"]["after"] += 1.0

    def observe_drop(self, lit: dict, groups: list[str]) -> None:
        """What you had up a bar into a drop."""
        dr = self.d["drop"]
        dr["drops"] += 1.0
        for g in groups:
            dr["groups"][g] = dr["groups"].get(g, 0.0) + (1.0 if g in lit else 0.0)
        self.dirty = True

    def score(self, yours: dict, mine: dict, groups: list[str]) -> float:
        """How close the assistant's own picture came to yours this bar (1 = the same)."""
        def level(lit, g):
            c = lit.get(g)
            return 0 if c is None else (1 if c.energy <= 2 else 2)
        if not groups:
            return 0.0
        same = sum(1.0 if level(yours, g) == level(mine, g) else 0.0 for g in groups)
        exact = sum(1.0 for g in groups if g in yours and g in mine and yours[g].id == mine[g].id)
        s = (same + 0.5 * exact) / (1.5 * len(groups))
        self.session["agree"] += s
        self.session["scored"] += 1
        return s

    # ---------------------------------------------------------------- using it
    def presence(self, section: str, energy: float, group: str) -> tuple[float, float]:
        on, tot = self.d["group_on"].get(f"{section}:{ebucket(energy)}", {}).get(group, [0.0, 0.0])
        return (on / tot if tot else 0.0), tot

    def party_count(self, section: str, energy: float) -> int | None:
        s, n = self.d["party"].get(f"{section}:{ebucket(energy)}", [0.0, 0.0])
        return int(round(s / n)) if n >= ENOUGH_BARS else None

    def cue_weight(self, section: str, cue_id: str) -> float:
        """1 = no opinion; more for cues you reach for in this kind of section."""
        pref = self.d["cue_pref"].get(section, {})
        tot = sum(pref.values())
        if tot < ENOUGH_CHANGES:
            return 1.0
        share = pref.get(cue_id, 0.0) / tot
        return 0.25 + 6.0 * share          # cues you never use there fade to a quarter

    def look_bars(self, section: str) -> int | None:
        v = sorted(self.d["look_bars"].get(section, []))
        if len(v) < ENOUGH_CHANGES:
            return None
        return snap_bars(v[len(v) // 2])

    def drop_groups(self, groups: list[str]) -> set[str] | None:
        dr = self.d["drop"]
        if dr["drops"] < 3:
            return None
        return {g for g in groups if dr["groups"].get(g, 0.0) / dr["drops"] >= 0.5}

    def changes_ahead(self) -> bool:
        t = self.d["timing"]
        return t["ahead"] >= 4 and t["ahead"] > 1.5 * t["after"]

    def summary(self) -> dict:
        h = self.d["history"]
        return {"shows": self.d["shows"], "bars": int(self.d["bars"]), "changes": int(self.d["changes"]),
                "match_now": round(self.session["agree"] / self.session["scored"], 3) if self.session["scored"] else None,
                "match_history": h[-30:],
                "look_bars": {s: self.look_bars(s) for s in ("groove", "drop", "breakdown")},
                "changes_ahead": self.changes_ahead()}
