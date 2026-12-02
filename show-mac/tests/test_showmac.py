"""Show Mac against real processes (stand-ins named like apps), with the Mac-only readings faked."""
import asyncio
import json
import os
import shutil
import subprocess
import time

import psutil
import pytest

from showmac.catalog import classify
from showmac.manager import Manager
from showmac.system import System


SLOW: set = set()  # pids the fake has moved to the efficiency cores


class FakeMac(System):
    """Real pause/resume of real processes; the efficiency-core move, memory pressure and the rest faked.
    (Linux won't let an ordinary user undo a priority drop; test_on_mac covers the real taskpolicy.)"""

    def __init__(self):
        super().__init__()
        self.mac = False
        self.pressure = "normal"
        self.awake = None
        self.naps = {}

    def demote(self, pid):
        SLOW.add(pid)

    def restore(self, pid):
        SLOW.discard(pid)

    def memory_pressure(self):
        return self.pressure

    def keep_awake(self, on):
        self.awake = on

    def app_nap(self, bundle, disabled):
        prev = self.naps.get(bundle)
        self.naps[bundle] = disabled
        return prev


@pytest.fixture
def apps(tmp_path):
    """Start stand-in apps: copies of bash under app names (busy, or idle on a builtin read)."""
    procs = {}

    def start(name, busy=False):
        exe = tmp_path / name
        shutil.copy(shutil.which("bash"), exe)
        procs[name] = subprocess.Popen([str(exe), "-c", "while :; do :; done" if busy else "read -t 300"],
                                       stdin=subprocess.PIPE)
        return procs[name]
    yield start
    for p in procs.values():
        try:
            os.kill(p.pid, 18)  # SIGCONT, in case a test left it paused
        except OSError:
            pass
        p.kill()
        p.wait()


def status(p):
    return psutil.Process(p.pid).status()


def nice(p):
    return 19 if p.pid in SLOW else 0


def tick(m, t, cpu=None):
    s = m.sample()
    if cpu is not None:
        s["cpu"] = cpu
    return asyncio.run(m.tick(t, s))


def test_catalog():
    assert classify("Resolume Arena") == "show" and classify("Lightkey") == "show" and classify("OBS") == "show"
    assert classify("Obsidian") == "app" and classify("mds_stores") == "background" and classify("WindowServer") == "critical"
    assert classify("Notion", extra_show=["notion"]) == "show"


def test_show_mode_moves_background_work_and_puts_it_back(apps, tmp_path):
    sync = apps("FakeSync")
    other = apps("FakeNotes")
    m = Manager(FakeMac(), home=tmp_path / "h")
    m.config["extra_background"] = ["FakeSync"]
    tick(m, 0)
    assert nice(sync) == 0
    m.set_show(True)
    tick(m, 1)
    assert nice(sync) == 19 and nice(other) == 0, "background work to the slow lane; ordinary apps untouched"
    assert m.sys.awake is True
    m.set_show(False)
    tick(m, 2)
    assert nice(sync) == 0 and m.sys.awake is False and not m.journal_path.exists()


def test_pause_and_resume_by_hand(apps, tmp_path):
    chrome = apps("FakeChrome")
    m = Manager(FakeMac(), home=tmp_path / "h")
    tick(m, 0)
    m.set_app("FakeChrome", "pause")
    time.sleep(0.1)
    assert status(chrome) == psutil.STATUS_STOPPED
    assert json.loads(m.journal_path.read_text())["paused"], "written down before anything else can go wrong"
    m.set_app("FakeChrome", "normal")
    time.sleep(0.1)
    assert status(chrome) != psutil.STATUS_STOPPED


def test_show_apps_and_macos_are_never_touched(apps, tmp_path):
    apps("Resolume Arena")
    m = Manager(FakeMac(), home=tmp_path / "h")
    tick(m, 0)
    with pytest.raises(ValueError, match="show app"):
        m.set_app("Resolume Arena", "pause")
    st = m.state()
    assert any(a["app"] == "Resolume Arena" and a["kind"] == "show" for a in st["apps"])


def test_auto_steps_in_when_busy_and_short_of_memory_then_backs_off(apps, tmp_path):
    hog = apps("FakeRender", busy=True)
    chrome = apps("FakeChrome")
    mac = FakeMac()
    m = Manager(mac, home=tmp_path / "h")
    m.config.update(may_pause=["FakeChrome"], calm_after=60.0)
    m.set_show(True)
    tick(m, 0, cpu=10)
    time.sleep(1.0)  # let the hog's CPU show up
    tick(m, 2, cpu=97)
    assert nice(hog) == 0, "one busy reading isn't enough"
    time.sleep(0.5)
    tick(m, 4, cpu=97)
    assert nice(hog) == 19, "sustained: the busiest other app goes to the slow lane"
    mac.pressure = "critical"
    tick(m, 6, cpu=50)
    time.sleep(0.1)
    assert status(chrome) == psutil.STATUS_STOPPED, "memory short: a 'may pause' app is paused"
    mac.pressure = "normal"
    tick(m, 8, cpu=20)
    assert status(chrome) == psutil.STATUS_STOPPED, "not undone straight away"
    tick(m, 70, cpu=20)
    time.sleep(0.1)
    assert status(chrome) != psutil.STATUS_STOPPED and nice(hog) == 0, "calm for a minute: automatic changes undone"
    assert any("calm" in e["msg"] for e in m.events)


def test_a_crashed_run_is_cleaned_up_next_time(apps, tmp_path):
    chrome = apps("FakeChrome")
    sync = apps("FakeSync")
    a = Manager(FakeMac(), home=tmp_path / "h")
    a.config["extra_background"] = ["FakeSync"]
    a.set_show(True)
    tick(a, 0)
    a.set_app("FakeChrome", "pause")
    time.sleep(0.1)
    assert status(chrome) == psutil.STATUS_STOPPED and nice(sync) == 19
    # ...the manager dies here without cleaning up
    b = Manager(FakeMac(), home=tmp_path / "h")
    assert b.recover() >= 2  # on a real Mac, its own Spotlight and sync processes were moved too
    time.sleep(0.1)
    assert status(chrome) != psutil.STATUS_STOPPED and nice(sync) == 0 and not b.journal_path.exists()


def test_quitting_puts_everything_back(apps, tmp_path):
    chrome = apps("FakeChrome")
    m = Manager(FakeMac(), home=tmp_path / "h")
    m.config["pause_in_show"] = ["FakeChrome"]
    tick(m, 0)
    m.set_show(True)
    tick(m, 1)
    time.sleep(0.1)
    assert status(chrome) == psutil.STATUS_STOPPED
    m.release_all()
    time.sleep(0.1)
    assert status(chrome) != psutil.STATUS_STOPPED and not m.journal_path.exists()


def test_dashboard_is_local_only(tmp_path):
    from aiohttp.test_utils import TestClient, TestServer

    from showmac.web import build_app

    async def go():
        m = Manager(FakeMac(), home=tmp_path / "h")
        await m.tick(0)
        client = TestClient(TestServer(build_app(m, 0)))
        await client.start_server()
        try:
            hdr = {"Host": f"localhost:{client.port}"}
            r = await client.get("/api/state", headers={"Host": "evil.example:80"})
            assert r.status == 403, "DNS rebinding: a strange Host is refused"
            r = await client.post("/api/show", json={"on": True}, headers=hdr)
            assert r.status == 403, "another web page can't switch it (no custom header)"
            # the real app is built for its own port; rebuild for this test server's port
        finally:
            await client.close()
        app = build_app(m, 1234)
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            hdr = {"Host": "localhost:1234", "X-Show-Mac": "1"}
            r = await client.get("/api/state", headers=hdr)
            assert r.status == 200 and "machine" in await r.json()
            r = await client.post("/api/show", json={"on": True}, headers=hdr)
            assert (await r.json())["show"] is True
            r = await client.post("/api/app", json={"app": "x", "action": "explode"}, headers=hdr)
            assert r.status == 400
            r = await client.get("/", headers=hdr)
            assert "Show Mac" in await r.text()
            await client.post("/api/show", json={"on": False}, headers=hdr)
        finally:
            await client.close()
    asyncio.run(go())
