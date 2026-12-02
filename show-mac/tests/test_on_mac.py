"""The macOS commands themselves. Runs only on a Mac (CI uses GitHub's Apple Silicon runners)."""
import asyncio
import platform
import subprocess
import time

import psutil
import pytest

from showmac.manager import Manager
from showmac.system import System

pytestmark = pytest.mark.skipif(platform.system() != "Darwin", reason="macOS only")


def test_readings():
    s = System()
    assert s.memory_pressure() in ("normal", "warning", "critical")
    assert isinstance(s.thermal(), str)
    g = s.gpu_percent()
    assert g is None or 0 <= g <= 100
    cores = s.core_counts()
    if platform.machine() == "arm64":
        assert cores.get("performance", 0) >= 1, cores
    print("readings:", s.memory_pressure(), s.thermal(), g, cores, "low power:", s.low_power_mode())


def test_efficiency_cores_pause_and_back():
    s = System()
    p = subprocess.Popen(["sleep", "60"])
    try:
        assert s.demote(p.pid) is None, "taskpolicy -b -p"
        assert s.restore(p.pid) is None, "taskpolicy -B -p"
        assert s.pause(p.pid) is None
        time.sleep(0.2)
        assert psutil.Process(p.pid).status() == psutil.STATUS_STOPPED
        assert s.resume(p.pid) is None
    finally:
        p.kill()


def test_keep_awake_follows_show_mode(tmp_path):
    m = Manager(home=tmp_path)
    asyncio.run(m.tick(0))
    m.set_show(True)
    time.sleep(0.5)
    assert any(p.info["name"] == "caffeinate" for p in psutil.process_iter(["name"]))
    asyncio.run(m.tick(1))
    m.release_all()
    assert not m.journal_path.exists()
