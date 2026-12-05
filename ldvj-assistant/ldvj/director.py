"""The director decides which cues to fire, beat by beat.

Modes
  opener     autonomous, core zone only, capped at energy 3, saves the big stuff
  headliner  autonomous, whole rig, builds toward big moments across the set
  copilot    you busk; it counts you into drops, catches missed drops, culls stale cues
  off        does nothing (TimeCoder / manual)

The director is pure logic: it takes beat positions and analysis state and
returns actions. It never touches MIDI/OSC itself, so the same code drives the
live engine and the offline TimeCoder.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass

from .analysis import BREAKDOWN, BUILD, DROP, END, GROOVE, INTRO, WAITING, StructureState
from .clock import BeatClock, BeatPos, countdown
from .profile import Cue, Profile
from .songmap import SongMap

AUTONOMOUS = ("opener", "headliner")
MODES = ("opener", "headliner", "copilot", "learn", "off")
WATCHING = ("copilot", "learn")      # you run the lights; the assistant watches and learns


@dataclass
class Act:
    kind: str          # "on" | "off"
    cue: Cue
    why: str
    beat: int


@dataclass
class Steer:
    drop_beat: int | None = None     # a person said "drop here"
    drop_size: int | None = None     # 1..5
    bias: int = 0                    # bigger/smaller nudges, -2..+2
    hold: bool = False               # freeze the current look
    blackout: bool = False


@dataclass
class Settings:
    set_minutes: float = 60.0
    opener_max: int = 3
    headliner_max: int = 5
    prefire_confidence: float = 0.7  # fire predicted drops on the beat above this
    copilot_safety: str = "auto"     # auto | warn | off
    copilot_autocull: bool = False
    cull_after_bars: int = 16
    look_change_bars: int = 16       # hold a groove look this long before changing it (profile: look_bars)


class Director:
    def __init__(self, profile: Profile, clock: BeatClock, mode: str = "headliner",
                 settings: Settings | None = None, seed: int = 7):
        self.profile = profile
        self.clock = clock
        self.mode = mode
        self.settings = settings or Settings()
        if settings is None and (profile.raw or {}).get("look_bars"):
            self.settings.look_change_bars = int(profile.raw["look_bars"])
        self.steer = Steer()
        self.rng = random.Random(seed)
        self.set_start: float | None = None
        self.active: dict[str, tuple[Cue, int]] = {}       # group -> (cue, since beat)
        self.accents: list[tuple[Cue, int | None]] = []    # (cue, release beat or None=held)
        self.user_open: dict[str, tuple[Cue, int]] = {}    # co-pilot: what the person has up
        self.user_last_fire_beat: int | None = None
        self.recent: dict[str, list[str]] = {}
        self.drop_fired_beat: int | None = None
        self.prefired_beat: int | None = None
        self.big_moment_times: list[float] = []
        self.pending_section: str | None = None
        self.alerts: list[str] = []
        self.last_look_bar = -999
        self.last_look_kind = None
        self.new_song_pending = False
        self.drop_size_used: int | None = None
        self._copilot_pending: int | None = None
        self.winding_to_wait = False                       # music stopped: easing the rig down
        self.party_last: set[str] = set()                  # fixture groups on party in the last look
        self.map = SongMap()                               # where we are in the song
        self.taste = None                                  # what it has learned from watching you
        self.shadow: "Director | None" = None              # Learn mode: its own choices, kept to itself
        self.ctx_section, self.ctx_energy = WAITING, 0.5
        self._drop_check: int | None = None
        self._last_sec_for_taste = None
        self.song_bar0: int | None = None                  # bar the current song started on

    # ------------------------------------------------------------------ set arc
    def start_set(self, t: float, minutes: float | None = None) -> None:
        self.set_start = t
        if minutes:
            self.settings.set_minutes = minutes
        self.big_moment_times.clear()

    def progress(self, t: float) -> float:
        if self.set_start is None:
            return 0.5
        return max(0.0, min(1.0, (t - self.set_start) / (self.settings.set_minutes * 60.0)))

    def mode_max(self) -> int:
        return self.settings.opener_max if self.mode == "opener" else self.settings.headliner_max

    def ceiling(self, t: float) -> int:
        """How big the show may go right now, before anyone steers it."""
        p = self.progress(t)

        def ss(x):
            x = max(0.0, min(1.0, x))
            return x * x * (3 - 2 * x)
        if self.mode == "opener":
            c = 2 + ss(p / 0.5)                       # 2 -> 3 over the first half
        else:
            c = 3 + ss(p / 0.4)                       # 3 -> 4 over the first 40%
            if self._big_moment_allowed(t):
                c = 5
        return int(max(1, min(self.mode_max(), round(c) + self.steer.bias)))

    def _big_moment_allowed(self, t: float) -> bool:
        p = self.progress(t)
        if p >= 0.75:
            return True                               # the closing stretch is for peaks
        if p < 0.3:
            return False
        spacing = max(10 * 60.0, 0.25 * self.settings.set_minutes * 60.0)
        return not self.big_moment_times or t - self.big_moment_times[-1] > spacing

    def zone_ok(self, cue: Cue) -> bool:
        return self.mode != "opener" or cue.zone == "core"

    # --------------------------------------------------------------- choosing
    def pick(self, group: str, tag: str, target: int, cap: int | None = None,
             change: bool = False) -> Cue | None:
        cap = self.mode_max() if cap is None else cap
        cands = [c for c in self.profile.cues
                 if c.group == group and c.has(tag) and self.zone_ok(c) and c.energy <= cap]
        if not cands:
            return None
        fitting = [c.energy for c in cands if c.energy <= target]
        if not fitting and self.profile.group_mode(group) == "layer":
            return None                  # a layer only comes up when it fits the moment
        best_e = max(fitting, default=min(c.energy for c in cands))
        pool = [c for c in cands if c.energy == best_e]
        current = self.active.get(group)
        if change and current and all(c.id == current[0].id for c in pool):
            # a new section should look new: step down to another fitting cue rather than stay put
            others = [c for c in cands if c.id != current[0].id and c.energy <= max(best_e, 1)]
            if others:
                e2 = max(c.energy for c in others)
                pool = [c for c in others if c.energy == e2]
        recent = self.recent.get(group, [])
        fresh = [c for c in pool if c.id not in recent[-2:]] or pool
        if current and len(fresh) > 1:
            fresh = [c for c in fresh if c.id != current[0].id] or fresh
        if self.taste is not None and len(fresh) > 1:
            # the cues you reach for in this kind of moment come up more often
            w = [self.taste.cue_weight(self.ctx_section, c.id) for c in fresh]
            return self.rng.choices(fresh, weights=w)[0]
        return self.rng.choice(fresh)

    # how many layers (chases, movers, FX over the base looks) a moment of this energy carries
    LAYERS_AT = {0: 0, 1: 0, 2: 1, 3: 2, 4: 3}

    def layer_budget(self, target: int) -> int:
        return self.LAYERS_AT.get(target, 99)

    # how many fixture groups (stage, floods, washes, movers, blinders...) are on their party
    # cue at once: the rest sit on their baseline, so there's contrast. All of them is a drop.
    PARTY_AT = {0: 0, 1: 0, 2: 0, 3: 1, 4: 2}

    def party_budget(self, target: int) -> int:
        base = self.PARTY_AT.get(target, 99)
        if base >= 99:
            return base
        if self.taste is not None:
            learned = self.taste.party_count(self.ctx_section, self.ctx_energy)
            if learned is not None:
                base = learned                 # as many as you usually have on party here
        if self.map.place.progress > 0.85 and self.ctx_section == GROOVE:
            base = max(0, base - 1)            # the song's nearly done: start giving some back
        return base

    def _skip_layer(self, group: str) -> bool:
        """A layer you almost never have up in this kind of moment stays down."""
        if self.taste is None:
            return False
        p, n = self.taste.presence(self.ctx_section, self.ctx_energy, group)
        return n >= 32 and p < 0.15

    def look_bars(self) -> int:
        if self.taste is not None:
            learned = self.taste.look_bars(GROOVE)
            if learned:
                return learned
        return self.settings.look_change_bars

    _NOT_FIXTURES = re.compile(r"colou?r|^res_|position|chase|big|moves|fx|effect|global", re.I)

    def fixture_groups(self) -> list[str]:
        """Groups that light fixtures up with a baseline / party pair (profile: groups: x: {fixtures: true})."""
        if getattr(self, "_fixtures", None) is None:
            out = []
            for g in self.profile.groups():
                opt = self.profile.group_opts.get(g, {})
                if self.profile.group_mode(g) not in ("look", "layer"):
                    continue
                if opt.get("fixtures") is not None:
                    if opt["fixtures"]:
                        out.append(g)
                elif not self._NOT_FIXTURES.search(g) and any(
                        c.energy >= 3 for c in self.profile.cues if c.group == g):
                    out.append(g)
            self._fixtures = out
        return self._fixtures

    def big_groups(self) -> list[str]:
        """Layer groups made only of drop cues: the big-moment looks."""
        out = []
        for g in self.profile.groups():
            cues = [c for c in self.profile.cues if c.group == g]
            if self.profile.group_mode(g) == "layer" and cues and all(c.tags == ["drop"] for c in cues):
                out.append(g)
        return out

    def _layers_on(self) -> list[str]:
        """Active layer groups, in the rig's order (earlier groups are the ones to keep)."""
        return [g for g in self.profile.groups()
                if g in self.active and self.profile.group_mode(g) == "layer"]

    def _look(self, tag: str | tuple, target: int, beat: int, why: str, cap: int | None = None,
              change: bool = False, grow: int | None = 1, layers: int | None = None,
              trim: bool = True, party: int | None = None) -> list[Act]:
        """One cue per look group, and layers on top as the energy allows: at most `layers` of
        them (by default from the energy), bringing in at most `grow` new ones per change so
        the rig builds up instead of everything arriving at once. trim=False leaves extra
        layers for ease_layers to take down one bar at a time."""
        acts = []
        tags = (tag,) if isinstance(tag, str) else tag      # first tag that has cues in the group wins
        budget = self.layer_budget(target) if layers is None else layers
        added = 0

        def choose(group, tgt, cp):
            for tg in tags:
                c = self.pick(group, tg, tgt, cp, change)
                if c is not None:
                    return c
            return None
        picks = {g: choose(g, target, cap) for g in self.profile.groups()
                 if self.profile.group_mode(g) not in ("accent", "manual")}
        # contrast: only so many fixture groups go to their party cue; the rest stay on their
        # baseline. Take turns, so a different one gets the party each time the look changes.
        n_party = self.party_budget(target) if party is None else party
        drop_set = self.taste.drop_groups(self.profile.groups()) if self.taste is not None else None
        partying = [g for g in self.fixture_groups() if picks.get(g) is not None and picks[g].energy >= 3]
        if len(partying) > n_party:
            last = self.party_last
            order = sorted(partying, key=lambda g: (g in last, self.rng.random()))
            keep = set(order[:n_party])
            calm_cap = min(cap if cap is not None else self.mode_max(), 2)
            for g in partying:
                if g not in keep:
                    picks[g] = choose(g, min(target, 2), calm_cap)
            self.party_last = keep
        else:
            self.party_last = set(partying)
        for group in self.profile.groups():
            mode = self.profile.group_mode(group)
            if mode in ("accent", "manual"):
                continue
            cue = picks[group]
            if cue is not None and mode == "layer" and group not in self.active:
                if (party is None or party < 99) and self._skip_layer(group):
                    continue                 # you don't use it here
                if party is not None and party >= 99 and drop_set is not None and group not in drop_set \
                        and group not in self.big_groups():
                    continue                 # not one you bring in on a drop
                if len(self._layers_on()) >= budget or (grow is not None and added >= grow):
                    continue                 # this layer waits for its turn
                added += 1
            if cue is None:
                # a layer (chase over the base, big look, FX) that doesn't fit any more lets go
                cur = self.active.get(group)
                if mode == "layer" and cur:
                    acts.append(Act("off", cur[0], f"{why}: layer down", beat))
                    del self.active[group]
                continue
            acts += self._activate(cue, beat, why)
        if trim:
            for group in self._layers_on()[budget:][::-1]:
                acts.append(Act("off", self.active[group][0], f"{why}: fewer layers", beat))
                del self.active[group]
        return acts

    def ease_layers(self, pos: BeatPos, keep: int, why: str, per_bar: int = 1) -> list[Act]:
        """Take layers down gently: one per bar until only `keep` are left (the last added go first)."""
        if not pos.is_downbeat:
            return []
        acts = []
        for group in self._layers_on()[keep:][::-1][:per_bar]:
            acts.append(Act("off", self.active[group][0], why, pos.beat))
            del self.active[group]
        return acts

    def _activate(self, cue: Cue, beat: int, why: str) -> list[Act]:
        acts = []
        cur = self.active.get(cue.group)
        if cur and cur[0].id == cue.id:
            return acts
        if cur and cue.exclusive and not self.profile.replaces(cue.group):
            acts.append(Act("off", cur[0], "replaced", beat))    # (a toggle group turns it off by itself)
        acts.append(Act("on", cue, why, beat))
        self.active[cue.group] = (cue, beat)
        self.recent.setdefault(cue.group, []).append(cue.id)
        self.recent[cue.group] = self.recent[cue.group][-6:]
        return acts

    def _accent(self, tag: str, size: int, beat: int, why: str, hold: int | None = None,
                until: int | None = None) -> list[Act]:
        """Fire the biggest fitting cue with this tag in each group (lights and video together).
        hold=0 keeps it up until released; until=beat releases it on that beat."""
        acts = []
        held = {c.id for c, _ in self.accents}
        for group in self.profile.groups():
            if self.profile.group_mode(group) == "manual":
                continue
            cands = [c for c in self.profile.cues if c.group == group and c.has(tag)
                     and self.zone_ok(c) and c.energy <= max(size, 1) and c.id not in held]
            if not cands:
                continue
            cue = max(cands, key=lambda c: c.energy)
            if until is not None:
                rel = until
            else:
                rel = None if hold == 0 else beat + (hold or cue.hold_beats or 1)
            self.accents.append((cue, rel))
            acts.append(Act("on", cue, why, beat))
        return acts

    # ---------------------------------------------------------------- steering
    def request_drop(self, beat: int | None, size: int | None) -> None:
        self.steer.drop_beat = beat
        self.steer.drop_size = None if size is None else max(1, min(5, int(size)))

    def nudge(self, delta: int) -> None:
        self.steer.bias = max(-2, min(2, self.steer.bias + delta))

    def drop_target(self, struct: StructureState) -> tuple[int | None, float]:
        if self.steer.drop_beat is not None:
            return self.steer.drop_beat, 1.0
        return struct.drop_expected_beat, struct.drop_confidence

    def drop_size(self, t: float, struct: StructureState) -> int:
        if self.steer.drop_size is not None:
            size = self.steer.drop_size
            return min(size, self.mode_max()) if self.mode == "opener" else size
        c = self.ceiling(t)
        # a long, strong build earns the full ceiling; a short one goes one below
        earned = c if (struct.build_bars >= 8 or struct.build_strength > 0.6) else c - 1
        return max(2, min(c, earned))

    # ------------------------------------------------------------------- beats
    def on_beat(self, pos: BeatPos, struct: StructureState, t: float) -> list[Act]:
        acts: list[Act] = []
        self.alerts = []
        # release finished accents
        keep = []
        for cue, rel in self.accents:
            if rel is not None and pos.beat >= rel:
                acts.append(Act("off", cue, "accent done", pos.beat))
            else:
                keep.append((cue, rel))
        self.accents = keep

        drop_beat, conf = self.drop_target(struct)
        if drop_beat is not None and pos.beat < drop_beat:
            beats_left = drop_beat - pos.beat
            if beats_left <= 8 * self.clock.beats_per_bar:
                # bars.beats to go, the way you'd count it in: 3.4 3.3 3.2 3.1 2.4 ... 1.1
                self.alerts.append(f"DROP {countdown(beats_left, self.clock.beats_per_bar)}")

        self.ctx_section, self.ctx_energy = struct.section, struct.energy
        if pos.is_downbeat:
            prev = self.map.place.section
            self.map.on_bar(pos.bar, struct.section, struct.song_number, struct.song_active)
            if self.mode in WATCHING:
                self._watch_bar(pos, struct, prev)
        if self.shadow is not None:
            self.shadow.on_beat(pos, struct, t)           # what it would have done (nothing is sent)
        if self.mode in AUTONOMOUS:
            acts += self._autonomous(pos, struct, t, drop_beat, conf)
        elif self.mode == "copilot":
            acts += self._copilot(pos, struct, t, drop_beat, conf)
        # a requested drop that has passed is spent
        if self.steer.drop_beat is not None and pos.beat > self.steer.drop_beat + 4:
            self.steer.drop_beat = None
            self.steer.drop_size = None
        return acts

    def on_section(self, section: str, bar: int, pos: BeatPos | None = None,
                   struct: StructureState | None = None, t: float = 0.0) -> list[Act]:
        """New section heard. If it's still early in the bar, change the look right now."""
        if self.shadow is not None:
            self.shadow.on_section(section, bar, pos, struct, t)
        if section not in (INTRO, BREAKDOWN, BUILD, GROOVE, END, WAITING):
            return []
        self.pending_section = section
        if pos is not None and struct is not None and self.mode in AUTONOMOUS \
                and pos.beat_in_bar <= 1 and not self.steer.hold and not self.steer.blackout:
            return self._pending_look(pos, struct, t)
        return []

    def _pending_look(self, pos: BeatPos, struct: StructureState, t: float) -> list[Act]:
        acts: list[Act] = []
        sec = self.pending_section
        self.pending_section = None
        ceiling = self.ceiling(t)
        if sec == WAITING:
            self.winding_to_wait = True      # the music stopped: let the rig down over a few bars
            acts += self._wind_step(pos, force=True)
        elif sec == END:
            acts += self._look(("end", "intro", "ambient", "breakdown"), 1, pos.beat, "end of the song", cap=2,
                               change=True, trim=False)
        elif sec == INTRO:
            self.winding_to_wait = False
            self.song_bar0 = pos.bar         # a new song: it builds up from here
            acts += self._intro_look(pos, struct, "intro: safe look")
        elif sec == BREAKDOWN:
            acts += self._look("breakdown", max(1, min(2, ceiling - 1)), pos.beat, "breakdown", change=True)
        elif sec == BUILD:
            acts += self._look("build", min(ceiling, 4), pos.beat, "build starts", change=True)
        elif sec == GROOVE and struct.section == GROOVE and not (self.last_look_bar == pos.bar
                                                                  and self.last_look_kind == "groove"):
            acts += self._look("groove", self._groove_target(struct, ceiling, pos), pos.beat, "groove back")
        self.last_look_bar = pos.bar
        self.last_look_kind = sec
        return acts

    def on_drop_detected(self, beat: int, struct: StructureState, t: float) -> list[Act]:
        """The music actually dropped (heard it). Fire now if nothing fired for it yet."""
        if self.shadow is not None:
            self.shadow.on_drop_detected(beat, struct, t)
        if self.mode in WATCHING:
            self._drop_check = beat + self.clock.beats_per_bar     # see what you've got up a bar in
        if self.drop_fired_beat is not None and abs(beat - self.drop_fired_beat) <= 3:
            return []
        if self.mode in AUTONOMOUS:
            return self._fire_drop(beat, struct, t, "drop heard")
        if self.mode == "copilot" and self.settings.copilot_safety != "off":
            recent = self.user_last_fire_beat is not None and beat - self.user_last_fire_beat <= 2
            if not recent:
                if self.settings.copilot_safety == "auto":
                    return self._fire_drop(beat, struct, t, "safety net: drop heard, nothing fired")
                self.alerts.append("DROP happened, nothing fired")
        return []

    def _fire_drop(self, beat: int, struct: StructureState, t: float, why: str) -> list[Act]:
        size = self.drop_size(t, struct)
        p = self.map.place
        if self.steer.drop_size is None and p.bar_in_song > 0 and p.drops_in_song <= 1 \
                and size >= 5 and p.progress < 0.5:
            size = 4                          # a song's first drop: keep the very biggest for its last
        big = size >= 3                     # a real drop: everything on, the one moment it's all on
        acts = self._look("drop", size, beat, f"{why} (size {size})", cap=max(size, 1), grow=None,
                          layers=99 if big else None, party=99 if big else None)
        if big:
            acts += self._big_moment(beat, size, why)
            acts += self._accent("drop_hit", size, beat, "drop hit")
        self.drop_fired_beat = beat
        self.drop_size_used = size
        self.last_look_bar = self.clock.position(beat).bar
        self.pending_section = None
        if size >= 5:
            self.big_moment_times.append(t)
        return acts

    def _big_moment(self, beat: int, size: int, why: str) -> list[Act]:
        """Hold a big-moment look over the drop (it lets go when the groove's next look comes)."""
        acts = []
        top = 5 if size >= 5 else 4         # (drop_size already saved the 5s for big moments)
        for g in self.big_groups():
            if g in self.active:
                continue
            cands = [c for c in self.profile.cues if c.group == g and self.zone_ok(c)]
            fit = [c for c in cands if c.energy <= top] or sorted(cands, key=lambda c: c.energy)[:1]
            if fit:
                best = max(c.energy for c in fit)
                acts += self._activate(self.rng.choice([c for c in fit if c.energy == best]), beat,
                                       f"{why}: big moment")
        return acts

    def _autonomous(self, pos: BeatPos, struct: StructureState, t: float,
                    drop_beat: int | None, conf: float) -> list[Act]:
        acts: list[Act] = []
        if self.steer.blackout:
            return acts
        size = self.drop_size(t, struct)

        # fire a predicted drop on the beat only when the grid is trustworthy; otherwise wait to hear it
        sure = conf >= self.settings.prefire_confidence and struct.grid_conf >= 0.4
        if drop_beat is not None and (sure or self.steer.drop_beat is not None):
            # strobe blinder through the last two bars of the build, let go on the drop
            if pos.beat == drop_beat - 2 * self.clock.beats_per_bar and size >= 3:
                acts += self._accent("build_strobe", size, pos.beat, "build strobe", until=drop_beat)
            # blackout on the last beat before a big drop
            if pos.beat == drop_beat - 1 and size >= 4:
                acts += self._accent("pre_drop", size, pos.beat, "breath before the drop")
            if pos.beat == drop_beat:
                acts += self._fire_drop(pos.beat, struct, t, "drop on the beat")
                self.prefired_beat = pos.beat
                return acts

        # a drop we fired on prediction that never came: go back to the build
        if self.prefired_beat is not None and pos.beat == self.prefired_beat + 2:
            if struct.section in (BUILD, BREAKDOWN) and (struct.last_drop_beat is None
                                                          or struct.last_drop_beat < self.prefired_beat - 2):
                self.drop_fired_beat = None
                acts += self._look("build", min(size, 4), pos.beat, "fake-out: back to the build")
            self.prefired_beat = None

        if self.steer.hold:
            return acts

        ceiling = self.ceiling(t)
        # change the look on the ONE, or straight away if the news arrived on beat 1-2 of the bar
        if self.pending_section is not None and pos.beat_in_bar <= 1:
            return acts + self._pending_look(pos, struct, t)

        if struct.section == WAITING:
            if pos.is_downbeat and self.winding_to_wait:
                acts += self._wind_step(pos)
            elif pos.is_downbeat and not self.active:
                acts += self._waiting_look(pos)
            return acts
        if struct.section == END:
            acts += self.ease_layers(pos, 0, "end of the song: layer down")
        elif struct.winding_down and struct.section == GROOVE:
            acts += self.ease_layers(pos, self.layer_budget(2), "song winding down")
        # the intro (no kick yet) and the outro: safe looks, stepping up only gently with the energy
        if pos.is_downbeat and struct.section in (INTRO, END):
            bars_since = pos.bar - self.last_look_bar
            if not self.active or (pos.is_phrase_start and bars_since >= self.settings.look_change_bars):
                acts += self._intro_look(pos, struct, "intro: safe look")
            return acts

        acts += self._strikes(pos, struct, ceiling)
        acts += self._anticipate(pos, struct, ceiling)

        # rotate looks at phrase tops while grooving (not straight after a drop)
        if pos.is_downbeat and struct.section in (GROOVE, DROP):
            bars_since = pos.bar - self.last_look_bar
            if self.new_song_pending and pos.is_phrase_start:
                self.new_song_pending = False
                self.recent.clear()           # the new song gets fresh colours, not the last song's
                self.song_bar0 = pos.bar
                acts += self._look("groove", self._groove_target(struct, ceiling, pos), pos.beat, "new song", change=True)
                self.last_look_bar = pos.bar
                self.last_look_kind = "groove"
            elif self._look_due(pos, bars_since):
                acts += self._look("groove", self._groove_target(struct, ceiling, pos), pos.beat, "new phrase",
                                   trim=not struct.winding_down)
                self.last_look_bar = pos.bar
                self.last_look_kind = "groove"
        return acts

    def _look_due(self, pos: BeatPos, bars_since: int) -> bool:
        """Change the groove look on the song's own blocks: every look_bars counted from where
        this section started (not from whenever we last changed), or at the change we expect."""
        hold = self.look_bars()
        p = self.map.place
        if bars_since < max(4, hold // 2):
            return False
        if p.bars_to_change is None:           # no song being followed: count from the last change
            return pos.is_phrase_start and bars_since >= hold
        if p.bars_to_change == 0 or (p.bar_in_section > 0 and p.bar_in_section % hold == 0):
            return True
        return bars_since >= 2 * hold

    def _anticipate(self, pos: BeatPos, struct: StructureState, ceiling: int) -> list[Act]:
        """The section probably changes at the next bar line: a fill on the last two beats."""
        p = self.map.place
        if struct.section != GROOVE or p.bars_to_change != 1 or p.change_conf < 0.45:
            return []
        if pos.beat_in_bar != self.clock.beats_per_bar - 2:
            return []
        target = self._groove_target(struct, ceiling, pos)
        if target < 3:
            return []
        return self._strike("strike", target, pos.beat, f"fill: change likely ({p.change_conf:.0%})")

    def _strike(self, tag: str, size: int, beat: int, why: str) -> list[Act]:
        """One piano strike/pulse (the router lets go of it after its pulse_beats)."""
        cands = [c for c in self.profile.cues if c.has(tag) and self.zone_ok(c) and c.energy <= max(size, 1)]
        if not cands:
            return []
        n = self._strike_n = getattr(self, "_strike_n", -1) + 1
        best = max(c.energy for c in cands)
        pool = sorted([c for c in cands if c.energy >= best - 1], key=lambda c: c.id)
        return [Act("on", pool[n % len(pool)], why, beat)]

    def _strikes(self, pos: BeatPos, struct: StructureState, ceiling: int) -> list[Act]:
        """Downbeat strikes in drops and big grooves; pulses on every beat at the end of a build."""
        if not pos.is_downbeat and struct.section != BUILD:
            return []
        if struct.section == DROP and pos.is_downbeat:
            size = self.drop_size_used or ceiling
            if size >= 3:
                return self._strike("strike", size, pos.beat, "drop strike")
        elif struct.section == GROOVE and pos.is_downbeat and pos.bar_in_phrase % 4 == 0:
            target = self._groove_target(struct, ceiling)
            if target >= 4:
                return self._strike("strike", target, pos.beat, "phrase strike")
        elif struct.section == BUILD:
            drop_beat, conf = self.drop_target(struct)
            if drop_beat is not None and 0 < drop_beat - pos.beat <= 2 * self.clock.beats_per_bar \
                    and (conf >= self.settings.prefire_confidence or self.steer.drop_beat is not None):
                return self._strike("pulse", min(ceiling, 4), pos.beat, "build pulse")
        return []

    def _groove_target(self, struct: StructureState, ceiling: int, pos: BeatPos | None = None) -> int:
        # energy 0..1 within the set maps onto 2..ceiling; a shaky grid keeps it modest
        if struct.grid_conf < 0.3 or getattr(struct, "winding_down", False):
            ceiling = min(ceiling, 2)        # (and the song winding down keeps it calm)
        if pos is not None and self.song_bar0 is not None and pos.bar - self.song_bar0 < self.clock.phrase_bars:
            ceiling = min(ceiling, 3)        # a song's first phrase: build up, don't arrive at full tilt
        return max(1, min(ceiling, 2 + round(struct.energy * (ceiling - 2))))

    def _intro_look(self, pos: BeatPos, struct: StructureState, why: str) -> list[Act]:
        """Gentle, safe cues while there's no kick: energy 1, up to 2 as the intro fills out."""
        target = 1 + (1 if struct.energy > 0.5 else 0)
        self.last_look_bar = pos.bar
        self.last_look_kind = "intro"
        return self._look(("intro", "ambient", "breakdown"), target, pos.beat, why, cap=2)

    def _wind_step(self, pos: BeatPos, force: bool = False) -> list[Act]:
        """The music stopped: accents off, then one layer per bar, then the calm waiting look."""
        if not (pos.is_downbeat or force):
            return []
        acts = [Act("off", c, "music stopped", pos.beat) for c, _ in self.accents]
        self.accents = []
        self.pending_section = None
        layers = self._layers_on()
        if layers:
            g = layers[-1]
            acts.append(Act("off", self.active[g][0], "music stopped: layer down", pos.beat))
            del self.active[g]
            return acts
        self.winding_to_wait = False
        return acts + self._waiting_look(pos)

    def _waiting_look(self, pos: BeatPos) -> list[Act]:
        """No song playing: one calm look, everything else let go."""
        acts = [Act("off", c, "waiting", pos.beat) for c, _ in self.accents]
        self.accents = []
        self.pending_section = None
        self.last_look_bar = pos.bar
        return acts + self._look(("waiting", "ambient", "intro"), 1, pos.beat, "waiting for a song", cap=1)

    def on_song_change(self) -> None:
        """A new song is playing (blended in, or a person said so): give it its own look at
        the next phrase top."""
        self.new_song_pending = True

    def shift_targets(self, beats: int) -> None:
        """The ONE moved by a person: a called drop moves with it."""
        if self.steer.drop_beat is not None:
            self.steer.drop_beat += beats

    # ------------------------------------------------------------------ learning
    def start_learning(self, taste) -> None:
        """Watch you: count what you do into taste; in Learn mode also run a shadow director."""
        self.taste = taste
        self.map.load_json(taste.d.get("songmap") or {})

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        if mode == "learn":
            if self.shadow is None:
                self.shadow = Director(self.profile, self.clock, "headliner", self.settings, seed=11)
                self.shadow.taste = self.taste
                self.shadow.map = self.map
                self.shadow.set_start = self.set_start
        else:
            self.shadow = None

    def your_lit(self) -> dict:
        """What you have up, per look/layer group (from your cues, Lightkey's feedback, the controller)."""
        lit = {}
        for c, _ in self.user_open.values():
            if self.profile.group_mode(c.group) in ("look", "layer"):
                lit[c.group] = c
        return lit

    def scored_groups(self) -> list[str]:
        return [g for g in self.profile.groups() if self.profile.group_mode(g) in ("look", "layer")]

    def _watch_bar(self, pos: BeatPos, struct: StructureState, prev_section: str) -> None:
        if self.taste is None or not struct.song_active:
            return
        lit = self.your_lit()
        groups = self.scored_groups()
        self.taste.observe_bar(struct.section, struct.energy, lit, self.fixture_groups(), groups)
        if prev_section != struct.section:
            self.taste.observe_section_change(pos.bar)
        if self.shadow is not None and lit:
            mine = {g: c for g, (c, _) in self.shadow.active.items() if g in groups}
            self.taste.score(lit, mine, groups)
        if self._drop_check is not None and pos.beat >= self._drop_check:
            self.taste.observe_drop(lit, groups)
            self._drop_check = None
        self.taste.d["songmap"] = self.map.to_json()

    # ------------------------------------------------------------------ copilot
    def note_user_cue(self, cue: Cue, on: bool, beat: int) -> None:
        if self.taste is not None and self.mode in WATCHING:
            pos = self.clock.position(beat)
            self.taste.observe_change(cue, on, self.ctx_section, pos.bar, pos.beat_in_bar, pos.bar_in_phrase,
                                      grouped=self.profile.group_mode(cue.group) in ("look", "layer"))
        if on:
            if cue.exclusive:
                for cid, (c, _) in list(self.user_open.items()):
                    if c.group == cue.group:
                        del self.user_open[cid]
            self.user_open[cue.id] = (cue, beat)
            self.user_last_fire_beat = beat
        else:
            self.user_open.pop(cue.id, None)

    def stale_cues(self, pos: BeatPos, struct: StructureState) -> list[tuple[Cue, str]]:
        out = []
        for cue, since in self.user_open.values():
            age_bars = (pos.beat - since) / self.clock.beats_per_bar
            if cue.has("build") and struct.section in (DROP, GROOVE) and age_bars >= 1:
                out.append((cue, "build cue still up after the drop"))
            elif cue.has("drop") and struct.section in (BREAKDOWN, BUILD):
                out.append((cue, "drop cue still up in the breakdown"))
            elif self.profile.group_mode(cue.group) == "accent" and age_bars >= 2:
                out.append((cue, "accent held too long"))
            elif not cue.exclusive and age_bars >= self.settings.cull_after_bars:
                out.append((cue, f"layered effect open {age_bars:.0f} bars"))
        return out

    def _copilot(self, pos: BeatPos, struct: StructureState, t: float,
                 drop_beat: int | None, conf: float) -> list[Act]:
        acts: list[Act] = []
        if drop_beat is not None and pos.beat == drop_beat and self.settings.copilot_safety == "auto" \
                and (conf >= 0.9 or self.steer.drop_beat is not None):
            # a confirmed drop and the person has nothing ready: catch it on the beat
            if self.user_last_fire_beat is None or pos.beat - self.user_last_fire_beat > 1:
                self._copilot_pending = pos.beat
        pend = self._copilot_pending
        if pend is not None and pos.beat == pend + 1:
            self._copilot_pending = None
            if self.user_last_fire_beat is None or self.user_last_fire_beat < pend - 1:
                acts += self._fire_drop(pos.beat, struct, t, "safety net: no cue on the drop")
        if pos.is_downbeat:
            stale = self.stale_cues(pos, struct)
            for cue, why in stale:
                self.alerts.append(f"CULL {cue.name}: {why}")
                if self.settings.copilot_autocull:
                    acts.append(Act("off", cue, f"auto-cull: {why}", pos.beat))
                    self.user_open.pop(cue.id, None)
        return acts

    # ------------------------------------------------------------------- manual
    def fire_manual(self, cue: Cue, beat: int) -> list[Act]:
        if self.profile.group_mode(cue.group) == "accent" or not cue.exclusive:
            return self._accent_cue(cue, beat)
        return self._activate(cue, beat, "manual")

    def _accent_cue(self, cue: Cue, beat: int) -> list[Act]:
        self.accents.append((cue, beat + (cue.hold_beats or 1)))
        return [Act("on", cue, "manual", beat)]

    def set_blackout(self, on: bool, beat: int) -> list[Act]:
        self.steer.blackout = on
        if on:
            return self._accent("blackout", 5, beat, "blackout", hold=0)
        cues = [c for c, _ in self.accents if c.has("blackout")]
        self.accents = [(c, r) for c, r in self.accents if not c.has("blackout")]
        return [Act("off", c, "blackout off", beat) for c in cues]

    def cull_all(self, beat: int) -> list[Act]:
        acts = [Act("off", c, "cull", beat) for c, _ in self.accents]
        self.accents = []
        if self.mode == "copilot":
            acts += [Act("off", c, "cull", beat) for c, _ in self.user_open.values()]
            self.user_open.clear()
        return acts

    def snapshot(self) -> dict:
        return {
            "mode": self.mode,
            "active": {g: c.name for g, (c, _) in self.active.items()},
            "accents": [c.name for c, _ in self.accents],
            "user_open": [{"id": c.id, "name": c.name, "since": b} for c, b in self.user_open.values()],
            "steer": {"drop_beat": self.steer.drop_beat, "drop_size": self.steer.drop_size,
                      "bias": self.steer.bias, "hold": self.steer.hold, "blackout": self.steer.blackout},
            "alerts": list(self.alerts),
            "set_minutes": self.settings.set_minutes,
            "song": self.map.place.as_dict(),
            "learned": self.taste.summary() if self.taste is not None else None,
            "shadow": {g: c.name for g, (c, _) in self.shadow.active.items()} if self.shadow is not None else None,
        }
