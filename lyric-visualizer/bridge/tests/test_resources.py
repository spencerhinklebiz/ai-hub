"""Resource manager, AI worker, remote backend with fallback."""
import asyncio

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from lyricviz.melt import Melter  # noqa: E402
from lyricviz.resources import LEVELS, ResourceManager, limits_for  # noqa: E402
from lyricviz.stream import FilterBackend, LiveStream, Reference, RemoteBackend, encode_jpeg  # noqa: E402
from lyricviz.worker import build_worker_app  # noqa: E402


def calm(**kw):
    m = {"cpu": 30.0, "mem_avail_mb": 4000.0, "mem_total_mb": 8192, "swap_mb": 0, "pressure": "normal",
         "thermal": "normal", "apps": {}, "show": {}}
    m.update(kw)
    return m


def test_limits_ladder_only_ever_tightens():
    prev = limits_for(0)
    for lvl in range(1, len(LEVELS)):
        lim = limits_for(lvl)
        assert lim["fps"] <= prev["fps"] and lim["size"] >= prev["size"] and lim["preview_fps"] <= prev["preview_fps"]
        prev = lim
    assert limits_for(len(LEVELS) - 1)["melt"] == "dissolve"


def test_eases_off_at_once_and_recovers_slowly():
    applied = []

    async def apply(lim):
        applied.append(lim)

    async def go():
        rm = ResourceManager(apply, profile="balanced", interval=2.0, recover_after=12.0)
        await rm.tick(0.0, calm(cpu=92))
        assert rm.level == 1 and applied, "busy CPU: one step down straight away"
        await rm.tick(1.0, calm(cpu=92))
        assert rm.level == 1, "no faster than one step per couple of seconds"
        await rm.tick(3.0, calm(cpu=92))
        assert rm.level == 2
        await rm.tick(5.0, calm(pressure="critical"))
        assert rm.level == 4, "critical memory pressure: two steps"
        for t in (7.0, 11.0, 15.0):
            await rm.tick(t, calm())
        assert rm.level == 4, "headroom has to last before anything is given back"
        await rm.tick(19.5, calm())
        assert rm.level == 3
        await rm.tick(21.0, calm(cpu=70))  # between "roomy" and "busy": hold
        await rm.tick(40.0, calm(cpu=70))
        assert rm.level == 3
        assert rm.state()["limiting"] and rm.state()["events"]
    asyncio.run(go())


def test_profiles_and_ndi_smoothness():
    async def go():
        show = ResourceManager(profile="show")
        await show.tick(0.0, calm(cpu=70))
        assert show.level == 1, "show profile leaves Resolume room at 70% CPU"
        bal = ResourceManager(profile="balanced")
        await bal.tick(0.0, calm(cpu=70))
        assert bal.level == 0
        counts = iter([(0, 0), (60, 0), (120, 20)])
        ndi = ResourceManager(show_stats=lambda: dict(zip(("ndi_frames", "ndi_late"), next(counts))))
        await ndi.tick(0.0, calm())
        await ndi.tick(2.0, calm())
        assert ndi.level == 0
        await ndi.tick(4.0, calm())
        assert ndi.level == 2, "a third of NDI frames late: the AI backs off hard"
        off = ResourceManager()
        off.enabled = False
        await off.tick(0.0, calm(cpu=99))
        assert off.level == 0 and off.limits == limits_for(0)
    asyncio.run(go())


def test_advice_for_a_tight_8gb_mac():
    rm = ResourceManager()
    tips = rm.advice(calm(mem_avail_mb=700, swap_mb=3000, apps={"Resolume": {"cpu": 60, "mem_mb": 1500}}))
    text = " ".join(tips)
    assert "8 GB" in text and "swapping" in text and "Resolume" in text


def test_sampler_reads_this_machine():
    pytest.importorskip("psutil")
    from lyricviz.resources import Sampler
    m = Sampler().sample()
    assert m["mem_total_mb"] > 0 and m["cores"] >= 1 and 0 <= m["cpu"] <= 100


def test_live_stream_obeys_limits():
    class Sized(FilterBackend):
        size = (576, 320)

        async def set_size(self, w, h, threads=None):
            self.size = (w, h)
            self.threads = threads

    async def go():
        b = Sized()
        lv = LiveStream(b, Reference("feedback"), Melter(160, 90), prompt_fn=lambda: ("", [], 0), size=(576, 320))
        lv.configure({"fps": 5})
        await lv.apply_limits(limits_for(len(LEVELS) - 1))
        assert lv.fps == 1.0 and lv.melter.mode == "dissolve" and b.size == (384, 192) and b.threads == 2
        await lv.apply_limits(limits_for(0))
        assert lv.fps == 5 and lv.melter.mode == "flow" and b.size == (576, 320) and lv.size == (576, 320)
    asyncio.run(go())


def frame_jpeg():
    im = np.zeros((96, 160, 3), np.uint8)
    cv2.circle(im, (80, 48), 30, (0, 200, 255), -1)
    return encode_jpeg(im)


def test_worker_and_remote_backend_with_fallback():
    from aiohttp.test_utils import TestServer

    class Fallback(FilterBackend):
        name = "local fallback"

    async def go():
        srv = TestServer(build_worker_app(FilterBackend(), token="s3cret"))
        await srv.start_server()
        url = str(srv.make_url("")).rstrip("/")
        try:
            rb = RemoteBackend(url, token="s3cret", fallback=Fallback(), retry_after=0.5)
            assert (await rb.warm())["app"] == "lyricviz-worker"
            out = await rb.img2img(frame_jpeg(), "a lantern", 0.6, 3, walk=0.2)
            assert out[:2] == b"\xff\xd8" and rb.stats["remote"] == 1 and "remote" in rb.name
            await rb.set_size(448, 256)

            wrong = RemoteBackend(url, token="nope")
            with pytest.raises(RuntimeError, match="401"):
                await wrong.img2img(frame_jpeg(), "x", 0.5, 1)
            await wrong.close()
            await rb.close()
        finally:
            await srv.close()
        # the worker has gone away: pictures keep coming from the local fallback
        out = await rb.img2img(frame_jpeg(), "a lantern", 0.6, 4)
        assert out[:2] == b"\xff\xd8" and rb.stats["fallback"] == 1 and "fallback" in rb.name
        out = await rb.img2img(frame_jpeg(), "a lantern", 0.6, 5)
        assert rb.stats["fallback"] == 2, "while marked down it doesn't wait on the dead worker"
        await rb.close()
    asyncio.run(go())


def test_worker_rejects_bad_requests():
    from aiohttp.test_utils import TestClient, TestServer

    async def go():
        client = TestClient(TestServer(build_worker_app(FilterBackend())))
        await client.start_server()
        try:
            r = await client.post("/img2img", json={"image": ""})
            assert r.status == 400
            r = await client.get("/health")
            assert r.status == 200
        finally:
            await client.close()
    asyncio.run(go())
