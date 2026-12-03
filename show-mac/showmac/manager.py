"""The manager: watches every app on the Mac and keeps the show apps fed.

Show mode on:
  - the Mac stays awake, and App Nap is turned off for the show apps
  - background work (Spotlight indexing, Photos analysis, iCloud and Dropbox sync, updates, backups...) moves
    to the efficiency cores, including anything of that kind that starts during the show
  - apps you've picked are paused
  - with Auto on, when the Mac gets busy, other busy apps move to the efficiency cores too; when memory runs
    short, the apps you've marked "may pause" are paused, biggest first. Once things are calm for a minute,
    the automatic changes are undone.
Show mode off, quitting Show Mac, or starting it again after a crash puts everything back as it was: every
change is written to a journal before it's made.
"""
from __future__ import annotations

import json
import logging
import os
import time
from collections import deque
from pathlib import Path

import psutil

from .catalog import classify, show_name
from .system import System, bundle_id, bundle_of

log = logging.getLogger("showmac")

HOME = Path.home() / ".showmac"
DEFAULT_CONFIG = {
    "auto": True,
    "cpu_busy": 85.0,        # % of the whole machine, sustained
    "calm_after": 60.0,      # seconds of calm before automatic changes are undone
    "may_pause": [],         # apps that Auto may pause when memory runs short
    "pause_in_show": [],     # apps paused for the whole show
    "extra_show": [],        # more apps to protect
    "extra_background": [],  # more apps to send to the efficiency cores
    "admin_spotlight": True, # with sudo: pause Spotlight indexing during the show
    "admin_timemachine": True,
}


class Manager:
    def __init__(self, system: System | None = None, home: Path | None = None, interval: float = 2.0):
        self.sys = system or System()
        self.home = Path(home) if home else HOME
        self.home.mkdir(parents=True, exist_ok=True)
        self.config_path = self.home / "config.json"
        self.journal_path = self.home / "journal.json"
        self.config = dict(DEFAULT_CONFIG)
        try:
            self.config.update(json.loads(self.config_path.read_text()))
        except (OSError, ValueError):
            pass
        self.interval = interval
        self.show_on = False
        self.intents: dict[str, dict] = {}   # app -> {"action": "demote"|"pause", "why": "you"|"auto"|"show"}
        self.demoted: dict[int, dict] = {}   # pid -> {"app", "ct"} (what we've actually done, for undoing)
        self.paused: dict[int, dict] = {}
        self.appnap: dict[str, object] = {}  # bundle id -> previous NSAppSleepDisabled
        self.admin_done: list[str] = []
        self._refused: dict = {}  # (pid, start time) macOS wouldn't let us change: don't retry every tick
        self.events: deque = deque(maxlen=40)
        self.level = "ok"
        self._busy_ticks = 0
        self._calm_since: float | None = None
        self.snapshot: dict = {}
        self.me = os.getpid()
        self._family = {self.me, os.getppid()}
        psutil.cpu_percent(None)
        psutil.cpu_percent(None, percpu=True)

    # ------------------------------------------------------------------ bookkeeping
    def note(self, msg):
        self.events.appendleft({"t": time.time(), "msg": msg})
        log.info("%s", msg)

    def save_config(self):
        self.config_path.write_text(json.dumps(self.config, indent=1))

    def _journal(self):
        data = {"demoted": self.demoted, "paused": self.paused, "appnap": self.appnap, "admin": self.admin_done}
        if any(data.values()):
            self.journal_path.write_text(json.dumps(data))
        elif self.journal_path.exists():
            self.journal_path.unlink()

    @staticmethod
    def _same(pid, ct):
        try:
            return abs(psutil.Process(pid).create_time() - ct) < 0.01
        except psutil.Error:
            return False

    def recover(self):
        """Undo whatever a previous run left behind (it crashed, or the Mac lost power mid-show)."""
        try:
            data = json.loads(self.journal_path.read_text())
        except (OSError, ValueError):
            return 0
        fixed = set()
        for pid, d in data.get("paused", {}).items():
            if self._same(int(pid), d["ct"]):
                self.sys.resume(int(pid))
                fixed.add(pid)
        for pid, d in data.get("demoted", {}).items():
            if self._same(int(pid), d["ct"]):
                self.sys.restore(int(pid))
                fixed.add(pid)
        n = len(fixed)
        for bundle, prev in data.get("appnap", {}).items():
            self.sys.app_nap(bundle, prev)
        for what in data.get("admin", []):
            self.sys.admin(what, False)
        self.journal_path.unlink()
        if n:
            self.note(f"put back {n} processes left changed by the last run")
        return n

    # ------------------------------------------------------------------ reading the machine
    def _app_of(self, info) -> tuple[str, Path | None]:
        name = info.get("name") or "?"
        app, folder = bundle_of(info.get("exe"))
        if name.lower().startswith("python") and info.get("cmdline"):
            cmd = " ".join(info["cmdline"])
            if "lyricviz" in cmd:
                return "Lyric Visualizer", None
            if "roomviz" in cmd:
                return "Room Visuals", None
            if "showmac" in cmd:
                return "Show Mac", None
        return app or name, folder

    def sample(self) -> dict:
        ncpu = psutil.cpu_count() or 1
        apps: dict[str, dict] = {}
        procs = []
        for p in psutil.process_iter(["pid", "name", "exe", "cpu_percent", "memory_info", "create_time", "username"],
                                     ad_value=None):
            info = p.info
            if (info.get("name") or "").lower().startswith("python"):
                try:
                    info["cmdline"] = p.cmdline()
                except psutil.Error:
                    info["cmdline"] = None
            app, folder = self._app_of(info)
            pid = info["pid"]
            kind = "self" if pid in self._family or app == "Show Mac" else classify(
                app, info.get("name") or "", self.config["extra_show"], self.config["extra_background"])
            mem = (info.get("memory_info").rss if info.get("memory_info") else 0) / 2**20
            cpu = (info.get("cpu_percent") or 0.0) / ncpu
            a = apps.setdefault(app, {"app": app, "kind": kind, "cpu": 0.0, "mem_mb": 0.0, "pids": [], "folder": folder,
                                      "show_name": show_name(app)})
            if kind in ("critical", "self"):  # one critical or own process makes the whole group untouchable
                a["kind"] = kind
            a["cpu"] += cpu
            a["mem_mb"] += mem
            a["pids"].append(pid)
            procs.append({"pid": pid, "app": app, "ct": info.get("create_time") or 0.0, "name": info.get("name")})
        vm = psutil.virtual_memory()
        try:
            swap = psutil.swap_memory().used / 2**20
        except Exception:
            swap = 0.0
        return {
            "t": time.time(),
            "cpu": psutil.cpu_percent(None),
            "cores": psutil.cpu_percent(None, percpu=True),
            "core_types": self.sys.core_counts(),
            "mem_total_mb": vm.total / 2**20,
            "mem_avail_mb": vm.available / 2**20,
            "swap_mb": swap,
            "pressure": self.sys.memory_pressure(),
            "thermal": self.sys.thermal(),
            "gpu": self.sys.gpu_percent(),
            "low_power": self.sys.low_power_mode(),
            "apps": apps,
            "procs": procs,
        }

    # ------------------------------------------------------------------ deciding
    def assess(self, s: dict) -> str:
        """ok, busy (CPU or heat) or strained (memory)."""
        mem_low = s["mem_avail_mb"] < 0.06 * s["mem_total_mb"]
        if s["pressure"] == "critical" or (s["pressure"] == "warning" and mem_low):
            return "strained"
        self._busy_ticks = self._busy_ticks + 1 if s["cpu"] > self.config["cpu_busy"] else 0
        if self._busy_ticks >= 2 or s["pressure"] == "warning" or s["thermal"] != "normal" or mem_low:
            return "busy"
        return "ok"

    def _touchable(self, a) -> bool:
        return a["kind"] in ("app", "background")

    def decide(self, s: dict, now: float):
        apps = s["apps"]
        level = self.assess(s)
        if level != self.level:
            self.note({"ok": "the Mac has room again", "busy": "the Mac is busy", "strained": "memory is running short"}[level])
            self.level = level
        if not self.show_on:
            return
        # background work: efficiency cores for the whole show
        for name, a in apps.items():
            if a["kind"] == "background" and name not in self.intents:
                self.intents[name] = {"action": "demote", "why": "show"}
        if not self.config["auto"]:
            return
        if level == "ok":
            if self._calm_since is None:
                self._calm_since = now
            if now - self._calm_since >= self.config["calm_after"]:
                undo = [n for n, i in self.intents.items() if i["why"] == "auto"]
                if undo:
                    self.note("calm for a minute: undoing automatic changes (" + ", ".join(undo) + ")")
                    for n in undo:
                        del self.intents[n]
            return
        self._calm_since = None
        if level in ("busy", "strained"):  # busy apps (not the show's) to the efficiency cores
            hogs = sorted((a for a in apps.values() if a["kind"] == "app" and a["cpu"] >= 5.0 and a["app"] not in self.intents),
                          key=lambda a: -a["cpu"])[:3]
            for a in hogs:
                self.intents[a["app"]] = {"action": "demote", "why": "auto"}
                self.note(f"{a['app']} ({a['cpu']:.0f}% CPU) moved to the efficiency cores while the Mac is busy")
        if level == "strained":  # pause one "may pause" app per tick, biggest first
            cands = sorted((a for a in apps.values() if a["app"] in self.config["may_pause"] and self._touchable(a)
                            and self.intents.get(a["app"], {}).get("action") != "pause"), key=lambda a: -a["mem_mb"])
            if cands:
                a = cands[0]
                self.intents[a["app"]] = {"action": "pause", "why": "auto"}
                self.note(f"memory short: paused {a['app']} ({a['mem_mb'] / 1024:.1f} GB)")

    # ------------------------------------------------------------------ doing
    def enforce(self, s: dict):
        changed = False
        want: dict[int, str] = {}
        for p in s["procs"]:
            i = self.intents.get(p["app"])
            a = s["apps"].get(p["app"])
            if i and a and self._touchable(a) and p["pid"] != self.me:
                want[p["pid"]] = i["action"]
        cts = {p["pid"]: p["ct"] for p in s["procs"]}
        for p in s["procs"]:
            pid, act = p["pid"], want.get(p["pid"])
            if act == "pause" and pid not in self.paused:
                err = self.sys.pause(pid)
                if err is None:
                    self.paused[pid] = {"app": p["app"], "ct": p["ct"]}
                    changed = True
            if act in ("demote", "pause") and pid not in self.demoted:
                err = self._refused.get((pid, p["ct"])) or self.sys.demote(pid)
                if err is None:
                    self.demoted[pid] = {"app": p["app"], "ct": p["ct"]}
                    changed = True
                else:
                    self._refused[(pid, p["ct"])] = err
                    s["apps"][p["app"]].setdefault("errors", set()).add(err[:80])
        for pid in list(self.paused):
            if want.get(pid) != "pause":
                if pid in cts and abs(cts[pid] - self.paused[pid]["ct"]) < 0.01:
                    self.sys.resume(pid)
                del self.paused[pid]
                changed = True
        for pid in list(self.demoted):
            if pid not in want:
                if pid in cts and abs(cts[pid] - self.demoted[pid]["ct"]) < 0.01:
                    self.sys.restore(pid)
                del self.demoted[pid]
                changed = True
        if changed:
            self._journal()

    async def tick(self, now: float | None = None, sample: dict | None = None) -> dict:
        now = time.monotonic() if now is None else now
        s = sample or self.sample()
        self.decide(s, now)
        self.enforce(s)
        self.snapshot = s
        return s

    # ------------------------------------------------------------------ commands
    def set_show(self, on: bool):
        if on == self.show_on:
            return
        self.show_on = on
        if on:
            self.note("show mode on")
            err = self.sys.keep_awake(True)
            if err:
                self.note(f"couldn't keep the Mac awake: {err}")
            for a in self.snapshot.get("apps", {}).values():
                if a["kind"] == "show" and a.get("folder"):
                    b = bundle_id(a["folder"])
                    if b and b not in self.appnap:
                        self.appnap[b] = self.sys.app_nap(b, True)
            for app in self.config["pause_in_show"]:
                self.intents[app] = {"action": "pause", "why": "show"}
            for what, key in (("spotlight", "admin_spotlight"), ("timemachine", "admin_timemachine")):
                if self.config[key] and self.sys.root:
                    if self.sys.admin(what, True) is None:
                        self.admin_done.append(what)
                        self.note({"spotlight": "Spotlight indexing paused", "timemachine": "Time Machine paused"}[what])
        else:
            self.note("show mode off: putting everything back")
            self.intents = {k: v for k, v in self.intents.items() if v["why"] == "you"}
            self.sys.keep_awake(False)
            for b, prev in self.appnap.items():
                self.sys.app_nap(b, prev)
            self.appnap = {}
            for what in self.admin_done:
                self.sys.admin(what, False)
            self.admin_done = []
        self._journal()

    def set_app(self, app: str, action: str):
        """From the dashboard: demote, pause, normal, may_pause, may_not_pause, pause_in_show, not_in_show."""
        a = self.snapshot.get("apps", {}).get(app)
        if action in ("demote", "pause"):
            if a is not None and not self._touchable(a):
                raise ValueError(f"{app} is {'a show app' if a['kind'] == 'show' else 'part of macOS'}: Show Mac won't touch it")
            self.intents[app] = {"action": action, "why": "you"}
            self.note(f"{app}: {'efficiency cores' if action == 'demote' else 'paused'} (by you)")
        elif action == "normal":
            if self.intents.pop(app, None):
                self.note(f"{app}: back to normal (by you)")
        elif action in ("may_pause", "may_not_pause", "pause_in_show", "not_in_show"):
            key = "may_pause" if action.startswith("may") else "pause_in_show"
            lst = [x for x in self.config[key] if x != app]
            if action in ("may_pause", "pause_in_show"):
                lst.append(app)
            self.config[key] = lst
            self.save_config()
        else:
            raise ValueError(f"unknown action {action}")
        if self.snapshot:
            self.enforce(self.snapshot)

    def release_all(self):
        """Quitting: everything back as it was."""
        self.set_show(False)
        self.intents = {}
        if self.snapshot:
            self.enforce(self.snapshot)
        for pid in list(self.paused):
            self.sys.resume(pid)
        for pid in list(self.demoted):
            self.sys.restore(pid)
        self.paused, self.demoted = {}, {}
        self._journal()

    # ------------------------------------------------------------------ for the dashboard
    def advice(self, s=None) -> list[str]:
        s = s or self.snapshot
        if not s:
            return []
        tips = []
        if s.get("low_power"):
            tips.append("Low Power Mode is on, which slows the whole Mac: turn it off in System Settings > Battery.")
        if s["swap_mb"] > 2048:
            tips.append(f"The Mac is using {s['swap_mb'] / 1024:.1f} GB of swap (memory on disk): quit apps you don't need for the show.")
        if s["thermal"] != "normal":
            tips.append("The Mac is hot and slowing itself down: give it airflow (raise it, point a fan at it).")
        if s.get("gpu") is not None and s["gpu"] > 90:
            tips.append(f"The graphics chip is at {s['gpu']:.0f}%: a smaller Resolume output size or fewer effect layers gives it room.")
        big = sorted((a for a in s["apps"].values() if a["kind"] == "app"), key=lambda a: -a["mem_mb"])[:3]
        if s["mem_avail_mb"] < 0.15 * s["mem_total_mb"] and big:
            tips.append("Memory is tight. Biggest apps you could quit: " + ", ".join(f"{a['app']} ({a['mem_mb'] / 1024:.1f} GB)" for a in big) + ".")
        if self.show_on and self.appnap:
            tips.append("App Nap is off for the show apps from their next launch: quit and reopen them once before the show.")
        if self.show_on and not self.sys.root and self.sys.mac:
            tips.append("Started without admin rights, so Spotlight indexing and Time Machine keep running (moved to the efficiency cores instead). For those too: sudo python -m showmac")
        return tips

    def state(self) -> dict:
        s = self.snapshot or {}
        apps = []
        for a in sorted(s.get("apps", {}).values(), key=lambda a: -(a["cpu"] * 4 + a["mem_mb"] / 256)):
            i = self.intents.get(a["app"], {})
            apps.append({"app": a["app"], "kind": a["kind"], "cpu": round(a["cpu"], 1), "mem_mb": round(a["mem_mb"]),
                         "n": len(a["pids"]), "action": i.get("action", ""), "why": i.get("why", ""),
                         "paused": sum(1 for p in a["pids"] if p in self.paused),
                         "demoted": sum(1 for p in a["pids"] if p in self.demoted),
                         "may_pause": a["app"] in self.config["may_pause"],
                         "pause_in_show": a["app"] in self.config["pause_in_show"],
                         "errors": sorted(a.get("errors", []))[:2]})
        machine = {k: s.get(k) for k in ("cpu", "cores", "core_types", "mem_total_mb", "mem_avail_mb", "swap_mb", "pressure",
                                          "thermal", "gpu", "low_power")}
        return {"show": self.show_on, "auto": self.config["auto"], "level": self.level, "machine": machine, "apps": apps,
                "events": list(self.events)[:15], "advice": self.advice(), "admin": self.sys.root, "mac": self.sys.mac,
                "counts": {"paused": len(self.paused), "demoted": len(self.demoted)}}
