"""Talking to the operating system. Everything the manager does goes through here, so it can be tested on
Linux and with a fake.

On a Mac:
  move to efficiency cores   taskpolicy -b -p PID  (Apple Silicon runs it on the E cores only; Intel Macs give
                             it the lowest CPU, disk and network priority). Undone with taskpolicy -B -p PID.
  pause / resume             SIGSTOP / SIGCONT. A paused app keeps its windows and data; macOS can compress or
                             swap its memory. If you click it while paused it shows a spinning wheel.
  keep awake                 caffeinate -dims (no display, idle or system sleep), tied to this program
  App Nap off                defaults write <bundle id> NSAppSleepDisabled -bool YES (applies the next time
                             the app opens)
  admin only (sudo)          mdutil -a -i off|on (Spotlight indexing), tmutil disable|enable (Time Machine),
                             purge (drop the file cache)
macOS won't let any program raise an app above normal priority, so the show apps get more by everything else
getting less.
"""
from __future__ import annotations

import os
import platform
import plistlib
import re
import signal
import subprocess
from pathlib import Path

IS_MAC = platform.system() == "Darwin"


def run(cmd, timeout=5) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def bundle_of(exe: str | None) -> tuple[str | None, Path | None]:
    """'/Applications/Google Chrome.app/Contents/Frameworks/.../Helper' -> ('Google Chrome', the .app folder)."""
    if not exe or ".app/" not in exe + "/":
        return None, None
    head = exe[: exe.index(".app") + 4]
    return Path(head).stem, Path(head)


def bundle_id(app_dir: Path | None) -> str | None:
    try:
        with open(app_dir / "Contents" / "Info.plist", "rb") as f:
            return plistlib.load(f).get("CFBundleIdentifier")
    except Exception:
        return None


class System:
    """The real machine."""

    def __init__(self):
        self.mac = IS_MAC
        self.root = hasattr(os, "geteuid") and os.geteuid() == 0
        self._caffeinate = None
        self._nice: dict[int, int] = {}

    # ---- readings that need macOS tools
    def memory_pressure(self) -> str:
        if not self.mac:
            return "normal"
        code, out = run(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"])
        return {"1": "normal", "2": "warning", "4": "critical"}.get(out.strip(), "normal")

    def thermal(self) -> str:
        if not self.mac:
            return "normal"
        code, out = run(["pmset", "-g", "therm"])
        m = re.search(r"CPU_Speed_Limit\s*=\s*(\d+)", out)
        if m and int(m.group(1)) < 100:
            return f"slowed to {m.group(1)}%"
        return "warning" if re.search(r"warning level", out, re.I) and not re.search(r"no thermal warning", out, re.I) else "normal"

    def gpu_percent(self) -> float | None:
        if not self.mac:
            return None
        code, out = run(["ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator"])
        vals = [int(v) for v in re.findall(r'"Device Utilization %"\s*=\s*(\d+)', out)]
        return float(max(vals)) if vals else None

    def low_power_mode(self) -> bool:
        if not self.mac:
            return False
        code, out = run(["pmset", "-g"])
        m = re.search(r"lowpowermode\s+(\d)", out)
        return bool(m and m.group(1) == "1")

    def core_counts(self) -> dict:
        if not self.mac:
            return {}
        out = {}
        for key, name in (("hw.perflevel0.logicalcpu", "performance"), ("hw.perflevel1.logicalcpu", "efficiency")):
            code, v = run(["sysctl", "-n", key])
            if code == 0 and v.strip().isdigit():
                out[name] = int(v)
        return out

    # ---- actions on processes
    def demote(self, pid: int) -> str | None:
        """Efficiency cores / lowest priority. Returns an error, or None."""
        if self.mac:
            code, out = run(["taskpolicy", "-b", "-p", str(pid)])
            return None if code == 0 else (out or f"taskpolicy failed ({code})")
        try:
            self._nice.setdefault(pid, os.getpriority(os.PRIO_PROCESS, pid))
            os.setpriority(os.PRIO_PROCESS, pid, 19)
            return None
        except OSError as e:
            return str(e)

    def restore(self, pid: int) -> str | None:
        if self.mac:
            code, out = run(["taskpolicy", "-B", "-p", str(pid)])
            return None if code == 0 else (out or f"taskpolicy failed ({code})")
        try:
            os.setpriority(os.PRIO_PROCESS, pid, self._nice.pop(pid, 0))
            return None
        except OSError as e:
            return str(e)

    def pause(self, pid: int) -> str | None:
        try:
            os.kill(pid, signal.SIGSTOP)
            return None
        except OSError as e:
            return str(e)

    def resume(self, pid: int) -> str | None:
        try:
            os.kill(pid, signal.SIGCONT)
            return None
        except OSError as e:
            return str(e)

    # ---- machine-wide
    def keep_awake(self, on: bool) -> str | None:
        if not self.mac:
            return None
        if on and self._caffeinate is None:
            try:
                self._caffeinate = subprocess.Popen(["caffeinate", "-dims", "-w", str(os.getpid())])
            except OSError as e:
                return str(e)
        elif not on and self._caffeinate is not None:
            self._caffeinate.terminate()
            self._caffeinate = None
        return None

    def app_nap(self, bundle: str, disabled: bool | None) -> bool | None:
        """Set NSAppSleepDisabled (None = remove our setting). Returns the previous value (None if unset)."""
        if not self.mac:
            return None
        code, out = run(["defaults", "read", bundle, "NSAppSleepDisabled"])
        prev = (out.strip() == "1") if code == 0 else None
        if disabled is None:
            run(["defaults", "delete", bundle, "NSAppSleepDisabled"])
        else:
            run(["defaults", "write", bundle, "NSAppSleepDisabled", "-bool", "YES" if disabled else "NO"])
        return prev

    def admin(self, what: str, on: bool) -> str | None:
        """Admin-only extras (run Show Mac with sudo). on=True means 'show mode on' (indexing/backups off)."""
        if not self.mac:
            return "only on a Mac"
        if not self.root:
            return "needs admin (start Show Mac with sudo)"
        cmd = {"spotlight": ["mdutil", "-a", "-i", "off" if on else "on"],
               "timemachine": ["tmutil", "disable" if on else "enable"],
               "purge": ["purge"]}[what]
        code, out = run(cmd, timeout=60)
        return None if code == 0 else (out or f"{cmd[0]} failed")
