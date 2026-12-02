"""Resource manager: give the AI whatever the show doesn't need, and never more.

Every couple of seconds it looks at the machine (CPU, memory, memory pressure, heat), at the other
show apps (Resolume, Lightkey: how much CPU and memory they're using), and at the show itself (is the
NDI output keeping its frame rate? how fast are AI pictures arriving?). Then it moves one step up or
down a ladder of AI settings: the cheapest things to give up first (browser preview rate), the most
visible last (picture size, AI pictures a second, melt quality, CPU threads).

Pressure moves it down at once (a show can't wait); headroom has to last a while before it moves back
up, so it doesn't see-saw. Three profiles:

  show      Resolume and Lightkey come first: the AI stops well short of a busy machine
  balanced  the default
  max       the AI takes everything that's free (rehearsal, or a dedicated AI machine)

The manager only ever caps what the director asked for; it never raises a setting above it.
"""
from __future__ import annotations

import logging
import os
import platform
import subprocess
import time
from collections import deque

log = logging.getLogger("lyricviz")

PROFILES = {
    "show": {"cpu": 65.0, "mem_mb": 1500.0, "label": "Show apps (Resolume, Lightkey)"},
    "balanced": {"cpu": 80.0, "mem_mb": 900.0, "label": "Balanced"},
    "max": {"cpu": 95.0, "mem_mb": 500.0, "label": "AI (use all that's free)"},
}

# Each level adds limits on top of the one before. size = index into localgen.SIZES.
LEVELS = [
    {},
    {"preview_fps": 8},
    {"fps": 3.0},
    {"size": 1},
    {"melt": "dissolve"},
    {"fps": 2.0, "preview_fps": 4},
    {"size": 2},
    {"fps": 1.0, "threads": 2, "preview_fps": 2},
]
FULL = {"fps": 99.0, "size": 0, "preview_fps": 20, "melt": "flow", "threads": None}

APPS = {"Resolume": ("arena", "avenue", "resolume"), "Lightkey": ("lightkey",)}


def limits_for(level: int) -> dict:
    out = dict(FULL)
    for step in LEVELS[1:level + 1]:
        for k, v in step.items():
            if k == "fps":
                out[k] = min(out[k], v)
            elif k == "size":
                out[k] = max(out[k], v)
            elif k == "preview_fps":
                out[k] = min(out[k], v)
            else:
                out[k] = v
    return out


def describe(lim: dict, sizes) -> list[str]:
    parts = []
    if lim["preview_fps"] < FULL["preview_fps"]:
        parts.append(f"browser preview {lim['preview_fps']}/s")
    if lim["fps"] < FULL["fps"]:
        parts.append(f"AI at most {lim['fps']:g}/s")
    if lim["size"]:
        w, h = sizes[lim["size"]]
        parts.append(f"AI pictures {w}x{h}")
    if lim["melt"] != "flow":
        parts.append("dissolve instead of melt")
    if lim["threads"]:
        parts.append(f"AI on {lim['threads']} CPU cores")
    return parts


class Sampler:
    """Reads the machine. Everything here is cheap; the slower checks (process list, macOS pressure and
    heat) run every few seconds."""

    def __init__(self):
        import psutil
        self.ps = psutil
        self.ncpu = psutil.cpu_count() or 1
        self.me = psutil.Process()
        self.apps: dict[str, list] = {}
        self._apps_at = 0.0
        self._slow_at = 0.0
        self._kids: dict = {}  # the AI process (--ai-process) counts as ours
        self.pressure = "normal"
        self.thermal = "normal"
        psutil.cpu_percent(None)
        self.me.cpu_percent(None)

    def _find_apps(self):
        found = {k: [] for k in APPS}
        for p in self.ps.process_iter(["name"]):
            n = (p.info.get("name") or "").lower()
            for app, keys in APPS.items():
                if any(k in n for k in keys):
                    try:
                        p.cpu_percent(None)
                        found[app].append(p)
                    except self.ps.Error:
                        pass
        self.apps = found

    def _slow(self):
        if platform.system() != "Darwin":
            return
        try:
            lvl = subprocess.run(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"], capture_output=True, text=True,
                                 timeout=2).stdout.strip()
            self.pressure = {"1": "normal", "2": "warning", "4": "critical"}.get(lvl, "normal")
        except Exception:
            pass
        try:
            out = subprocess.run(["pmset", "-g", "therm"], capture_output=True, text=True, timeout=2).stdout
            limit = [int(l.split("=")[1]) for l in out.splitlines() if "CPU_Speed_Limit" in l]
            self.thermal = "throttled" if (limit and limit[0] < 100) or "warning level" in out.lower() and "no thermal" not in out.lower() else "normal"
        except Exception:
            pass

    def sample(self) -> dict:
        now = time.monotonic()
        if now - self._apps_at > 5:
            self._apps_at = now
            self._find_apps()
        if now - self._slow_at > 5:
            self._slow_at = now
            self._slow()
        vm = self.ps.virtual_memory()
        try:
            swap = self.ps.swap_memory().used / 2**20
        except Exception:
            swap = 0.0
        apps = {}
        for app, procs in self.apps.items():
            cpu = mem = 0.0
            for p in procs:
                try:
                    cpu += p.cpu_percent(None)
                    mem += p.memory_info().rss / 2**20
                except self.ps.Error:
                    pass
            if procs:
                apps[app] = {"cpu": round(cpu / self.ncpu, 1), "mem_mb": round(mem)}
        my_cpu, my_mem = self.me.cpu_percent(None), self.me.memory_info().rss
        try:
            kids = {k.pid: k for k in self.me.children(recursive=True)}
        except self.ps.Error:
            kids = {}
        for pid, k in kids.items():
            try:
                k = self._kids.setdefault(pid, k)
                my_cpu += k.cpu_percent(None)
                my_mem += k.memory_info().rss
            except self.ps.Error:
                pass
        self._kids = {pid: k for pid, k in self._kids.items() if pid in kids}
        return {
            "cpu": self.ps.cpu_percent(None),
            "bridge_cpu": round(my_cpu / self.ncpu, 1),
            "bridge_mem_mb": round(my_mem / 2**20),
            "mem_avail_mb": round(vm.available / 2**20),
            "mem_total_mb": round(vm.total / 2**20),
            "swap_mb": round(swap),
            "pressure": self.pressure,
            "thermal": self.thermal,
            "apps": apps,
            "cores": self.ncpu,
        }


class ResourceManager:
    """Decides the AI's limits. `show_stats()` returns {"ndi_frames", "ndi_late", "ai_fps"} (counters are
    cumulative); `apply(limits)` puts limits into effect (async)."""

    def __init__(self, apply=None, show_stats=None, sampler=None, profile="balanced", sizes=None, interval=2.0,
                 recover_after=12.0):
        from .localgen import SIZES
        self.apply = apply
        self.show_stats = show_stats or (lambda: {})
        self.sampler = sampler
        self.profile = profile if profile in PROFILES else "balanced"
        self.sizes = sizes or SIZES
        self.interval = interval
        self.recover_after = recover_after
        self.level = 0
        self.last = {}
        self.events: deque = deque(maxlen=12)
        self._good_since = None
        self._changed_at = float("-inf")
        self._prev_ndi = None
        self.enabled = True

    def set_profile(self, name):
        if name in PROFILES and name != self.profile:
            self.profile = name
            self._note(f"profile: {PROFILES[name]['label']}")
            self._good_since = None

    def _note(self, msg):
        self.events.appendleft({"t": time.time(), "msg": msg})
        log.info("resources: %s", msg)

    @property
    def limits(self) -> dict:
        return limits_for(self.level if self.enabled else 0)

    def assess(self, m: dict, now: float) -> tuple[int, list[str]]:
        """-> (steps to move: +1/+2 = more careful, -1 = relax, 0 = hold, reasons)."""
        prof = PROFILES[self.profile]
        reasons = []
        severe = False
        st = m.get("show", {})
        late = st.get("ndi_late_frac")
        if late is not None and late > 0.05:
            reasons.append(f"NDI output dropping frames ({late:.0%})")
            severe = severe or late > 0.15
        if m["cpu"] > prof["cpu"]:
            reasons.append(f"CPU {m['cpu']:.0f}% (limit {prof['cpu']:.0f}%)")
        if m["mem_avail_mb"] < prof["mem_mb"]:
            reasons.append(f"memory low ({m['mem_avail_mb']:.0f} MB free)")
        if m["pressure"] != "normal":
            reasons.append(f"macOS memory pressure {m['pressure']}")
            severe = severe or m["pressure"] == "critical"
        if m["thermal"] != "normal":
            reasons.append("the Mac is hot and slowing itself down")
        if reasons:
            self._good_since = None
            return (2 if severe else 1), reasons
        roomy = (m["cpu"] < prof["cpu"] - 15 and m["mem_avail_mb"] > prof["mem_mb"] * 1.3
                 and (late is None or late < 0.01))
        if roomy:
            if self._good_since is None:
                self._good_since = now
            if now - self._good_since >= self.recover_after:
                self._good_since = now
                return -1, ["plenty of headroom"]
        else:
            self._good_since = None
        return 0, []

    def _show(self, now):
        s = dict(self.show_stats() or {})
        frames, late = s.get("ndi_frames"), s.get("ndi_late")
        if frames is not None and late is not None:
            if self._prev_ndi is not None:
                df, dl = frames - self._prev_ndi[0], late - self._prev_ndi[1]
                s["ndi_late_frac"] = (dl / df) if df > 0 else 0.0
            self._prev_ndi = (frames, late)
        return s

    async def tick(self, now=None, metrics=None) -> dict:
        now = time.monotonic() if now is None else now
        m = dict(metrics) if metrics is not None else self.sampler.sample()
        if not m.get("show"):
            m["show"] = self._show(now)
        move, reasons = self.assess(m, now) if self.enabled else (0, [])
        before = self.level
        # one step per couple of seconds (time to see its effect), but something severe can't wait
        if move > 0 and self.level < len(LEVELS) - 1 and (move > 1 or now - self._changed_at >= self.interval * 1.4):
            self.level = min(len(LEVELS) - 1, self.level + move)
        elif move < 0 and self.level > 0:
            self.level -= 1
        if self.level != before:
            self._changed_at = now
            what = ", ".join(describe(self.limits, self.sizes)) or "no limits"
            self._note(("easing off: " if self.level > before else "giving back: ") + "; ".join(reasons) + f" → {what}")
            if self.apply:
                await self.apply(self.limits)
        self.last = m
        return m

    def advice(self, m=None) -> list[str]:
        m = m or self.last
        if not m:
            return []
        tips = []
        total = m.get("mem_total_mb", 0)
        if total and total <= 8 * 1024 + 512 and m.get("mem_avail_mb", 1e9) < 1500:
            tips.append("8 GB Mac with little memory free: close browsers and other apps during the show.")
        if m.get("swap_mb", 0) > 1500:
            tips.append(f"The Mac is swapping ({m['swap_mb'] / 1024:.1f} GB): picture hiccups likely. Close apps or move the AI to another machine.")
        r = m.get("apps", {}).get("Resolume")
        if r and r["cpu"] > 50:
            tips.append(f"Resolume is using {r['cpu']:.0f}% of the CPU: lighter effects or a lower Resolume output size free up room for the AI.")
        if self.level >= len(LEVELS) - 2:
            tips.append("The AI is at its lightest setting. For more, run it on another machine (remote worker).")
        if m.get("thermal") != "normal":
            tips.append("The Mac is hot: raise it for airflow or use a fan; it runs everything slower when hot.")
        return tips

    def state(self) -> dict:
        return {"profile": self.profile, "profiles": {k: v["label"] for k, v in PROFILES.items()}, "level": self.level,
                "max_level": len(LEVELS) - 1, "limits": self.limits, "limiting": describe(self.limits, self.sizes),
                "metrics": self.last, "events": list(self.events), "advice": self.advice(), "enabled": self.enabled}


def lower_priority(level=10):
    """Make the calling process yield to the show apps (POSIX nice; macOS also uses it for scheduling)."""
    try:
        os.nice(level)
        return True
    except (AttributeError, OSError):
        return False
