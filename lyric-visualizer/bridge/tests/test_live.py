"""Live mode: melt, keyframe loop, backends (fal against a mock server), HTTP endpoints."""
import asyncio
import base64
import os

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from lyricviz.hub import Hub  # noqa: E402
from lyricviz.imagine import Imaginer  # noqa: E402
from lyricviz.melt import Melter  # noqa: E402
from lyricviz.server import build_app  # noqa: E402
from lyricviz.stream import FalBackend, FilterBackend, LiveStream, Reference, encode_jpeg  # noqa: E402


def keyframe(cx, col, w=1024, h=576, texture=False):
    im = np.zeros((h, w, 3), np.uint8)
    im[:] = (40, 20, 60)
    if texture:  # like real images: detail the flow can lock on to
        rng = np.random.default_rng(5)
        im[:] = cv2.GaussianBlur(rng.integers(0, 90, (h, w, 3)).astype(np.uint8), (0, 0), 3)
    cv2.circle(im, (cx, h // 2), 110, col, -1)
    if texture:
        for k in range(6):
            cv2.circle(im, (cx - 60 + 24 * k, h // 2 - 40 + 15 * (k % 3)), 9, (0, 0, 0), -1)
    return encode_jpeg(im, 92)


def blob_x(frame, channel):
    """x centre of the bright blob in one colour channel."""
    m = frame[..., channel] > 150
    xs = np.nonzero(m)[1]
    return xs.mean() if len(xs) else None


def test_melt_slides_instead_of_cutting():
    m = Melter(480, 270, wobble=0.0)
    m.push(keyframe(420, (255, 80, 80), texture=True), 10.0)  # blue (BGR) textured circle
    assert m.ready
    m.push(keyframe(560, (255, 80, 80), texture=True), 10.5)  # same circle, moved right
    xs = [blob_x(m.frame(10.5 + m.dur * k), 0) for k in (0.0, 0.5, 1.0)]
    assert xs[0] < xs[1] < xs[2], xs  # the shape travels through the middle...
    mid = m.frame(10.5 + m.dur * 0.5)
    assert (mid[..., 0] > 150).sum() < 1.6 * (m.frame(10.5 + m.dur)[..., 0] > 150).sum()  # ...as one shape, not two ghosts
    assert mid.shape == (270, 480, 4) and mid.dtype == np.uint8 and (mid[..., 3] == 255).all()


def test_melt_never_jumps_when_a_keyframe_arrives_early():
    m = Melter(320, 180, wobble=0.0)
    m.push(keyframe(200, (255, 255, 255)), 0.0)
    m.push(keyframe(800, (255, 255, 255)), 1.0)
    before = m.frame(1.2).astype(int)
    m.push(keyframe(400, (80, 255, 80)), 1.2)  # mid-morph
    after = m.frame(1.2).astype(int)
    assert np.abs(before - after).mean() < 3  # the new morph starts from what was on screen


def test_dissolve_fallback_and_bad_input():
    m = Melter(160, 90, mode="dissolve", wobble=0)
    assert not m.push(b"not an image")
    assert m.frame() is None
    m.push(keyframe(512, (0, 0, 255)), 0)
    m.push(keyframe(512, (255, 0, 0)), 1)
    f = m.frame(1 + m.dur / 2)
    assert 60 < f[45, 80, 0] < 200 and 60 < f[45, 80, 2] < 200


class SlowBackend:
    """Answers out of order: the first request is slowest."""
    name, ai = "slow", True

    def __init__(self):
        self.calls = 0

    async def img2img(self, image, prompt, strength, seed, palette=(), walk=0.0):
        self.calls += 1
        n = self.calls
        await asyncio.sleep(0.3 if n == 1 else 0.05)
        return keyframe(100 * n % 900 + 50, (255, 255, 255))


def test_live_loop_drops_stale_results_and_reports():
    async def go():
        statuses = []
        lv = LiveStream(SlowBackend(), Reference("feedback"), Melter(320, 180), prompt_fn=lambda: ("a red door", ["#ff0000"], 1),
                        on_status=statuses.append, size=(256, 144))
        lv._seed_frame = np.full((144, 256, 3), 90, np.uint8)
        lv.configure({"live": True, "fps": 5, "inflight": 3})
        await asyncio.sleep(1.0)
        lv.configure({"live": False})
        await asyncio.sleep(0.05)
        assert lv.stats["shown"] >= 3
        assert lv.stats["dropped"] >= 1, "the slow first answer arrived after newer ones and was dropped"
        assert lv.melter.ready and not lv.running
        assert any("keyframes/s" in s for s in statuses)
    asyncio.run(go())


def test_live_waits_for_the_room():
    async def go():
        lv = LiveStream(FilterBackend(), Reference("feedback"), Melter(160, 90), prompt_fn=lambda: ("", [], 0), size=(160, 96))
        lv.configure({"live": True, "fps": 5})
        await asyncio.sleep(0.4)
        lv.stop()
        assert lv.stats["sent"] == 0
    asyncio.run(go())


def test_reference_file_and_push(tmp_path):
    p = tmp_path / "ref.png"
    cv2.imwrite(str(p), np.full((50, 80, 3), 200, np.uint8))
    r = Reference(str(p))
    assert r.kind == "file" and r.frame().shape == (50, 80, 3)
    assert r.push(keyframe(100, (0, 0, 255), 200, 100))
    assert r.frame().shape == (100, 200, 3)  # a pushed phone frame wins for a while
    assert not r.push(b"junk")
    fb = Reference("feedback")
    assert fb.frame(None) is None
    assert fb.frame(np.zeros((10, 10, 4), np.uint8)).shape == (10, 10, 3)
    assert Reference("camera:7").frame() is None  # no camera here: no crash


def test_filter_backend_is_labelled_not_ai():
    out = asyncio.run(FilterBackend().img2img(keyframe(300, (0, 255, 0), 256, 144), "x", 0.6, 3, ["#ff8800"]))
    assert out[:2] == b"\xff\xd8" and FilterBackend.ai is False


def test_fal_backend_request_and_both_answer_shapes():
    from aiohttp import web
    from aiohttp.test_utils import TestServer

    seen = []
    png = keyframe(100, (0, 0, 255), 64, 64)

    async def run_model(request):
        seen.append((request.match_info["model"], request.headers.get("Authorization"), await request.json()))
        if len(seen) == 1:
            return web.json_response({"images": [{"url": "data:image/jpeg;base64," + base64.b64encode(png).decode()}]})
        return web.json_response({"images": [{"url": str(request.url.with_path("/file.jpg"))}]})

    async def file(request):
        return web.Response(body=png, content_type="image/jpeg")

    async def go():
        app = web.Application()
        app.router.add_post("/{model:.+}", run_model)
        app.router.add_get("/file.jpg", file)
        srv = TestServer(app)
        await srv.start_server()
        try:
            fb = FalBackend("fal-ai/some-model/image-to-image", key="test-key", base=str(srv.make_url("")))
            a = await fb.img2img(b"\xff\xd8ref", "a door of light", 0.5, 2**40 + 7)
            b = await fb.img2img(b"\xff\xd8ref", "a door of light", 0.5, 7)
            await fb.close()
            assert a == png and b == png
            model, auth, body = seen[0]
            assert model == "fal-ai/some-model/image-to-image" and auth == "Key test-key"
            assert body["image_url"].startswith("data:image/jpeg;base64,") and body["strength"] == 0.5
            assert 0 <= body["seed"] < 2**31 and body["prompt"] == "a door of light"
            with pytest.raises(RuntimeError, match="FAL_KEY"):
                await FalBackend(key="").img2img(b"", "x", 0.5, 1)
        finally:
            await srv.close()
    asyncio.run(go())


def test_imaginer_live_end_to_end_over_http():
    from aiohttp.test_utils import TestClient, TestServer

    async def go():
        hub = Hub()
        lv = LiveStream(FilterBackend(), Reference("feedback"), Melter(320, 180), prompt_fn=None, size=(320, 192))
        im = Imaginer(broadcast=hub.imagine_broadcast, live=lv)
        hub.imaginer = im
        client = TestClient(TestServer(build_app(hub)))
        await client.start_server()
        try:
            r = await client.get("/api/imagine/live.jpg")
            assert r.status == 404  # nothing yet
            ctl = await client.ws_connect("/ws")
            await ctl.send_json({"type": "hello", "role": "control"})
            await ctl.send_json({"type": "imagine:heard", "source": "Kitchen", "text": "the ocean at night, waves and stars"})
            await ctl.send_json({"type": "imagine:live", "settings": {"live": True, "fps": 5}})
            for _ in range(60):
                await asyncio.sleep(0.05)
                if lv.stats["shown"] >= 2:
                    break
            assert lv.stats["shown"] >= 2, lv.stats
            assert lv._seed_frame is not None, "with no reference, a first canvas is painted from the prompt"
            r = await client.get("/api/imagine/live.jpg")
            assert r.status == 200 and (await r.read())[:2] == b"\xff\xd8"
            r = await client.get("/api/imagine/live.mjpg?fps=10")
            chunk = await r.content.read(4096)
            assert r.headers["Content-Type"].startswith("multipart/x-mixed-replace") and b"--frame" in chunk
            r.close()
            r = await client.post("/api/imagine/reference", data=keyframe(300, (0, 255, 0), 320, 180))
            assert r.status == 200
            r = await client.post("/api/imagine/reference", data=b"nope")
            assert r.status == 400
            st = im.live_state()
            assert st["on"] and st["backend"] == "test-filter" and st["ai"] is False
            await ctl.send_json({"type": "imagine:live", "settings": {"live": False}})
            await asyncio.sleep(0.1)
            assert not lv.running
            await ctl.close()
        finally:
            await im.stop()
            await client.close()
    asyncio.run(go())


@pytest.mark.skipif(not os.environ.get("LYRICVIZ_TEST_LOCAL_MODEL"), reason="set LYRICVIZ_TEST_LOCAL_MODEL=<folder> to run the real model")
def test_local_model_makes_an_image():
    from lyricviz.localgen import LocalSD
    sd = LocalSD(os.environ["LYRICVIZ_TEST_LOCAL_MODEL"], 512, 320)
    ref = np.zeros((320, 512, 3), np.uint8)
    cv2.circle(ref, (256, 160), 90, (255, 200, 40), -1)
    out = sd.generate("a glowing sun over a dark ocean, painterly", ref, 0.6, 1)
    assert out.shape == (320, 512, 3) and out.std() > 10
    again = sd.generate("a glowing sun over a dark ocean, painterly", ref, 0.6, 1)
    assert np.abs(out.astype(int) - again).mean() < 2, "same input and seed gives the same frame (no flicker)"


def test_noise_walk_is_smooth_and_keeps_moving():
    from lyricviz.localgen import LocalSD
    sd = LocalSD.__new__(LocalSD)  # just the noise maths, no model
    sd.engine = type("E", (), {"w": 64, "h": 64})()
    sd._noise = {}
    a, b, far = sd.noise(5, 0.0), sd.noise(5, 0.1), sd.noise(5, 3.0)
    assert np.allclose(sd.noise(5, 1.0), sd.noise(6, 0.0), atol=1e-5), "whole steps land on the next pattern"
    step = np.abs(b - a).mean()
    assert 0 < step < 0.5 * np.abs(far - a).mean(), "a small step changes a little; a long walk changes a lot"
    assert 0.8 < sd.noise(5, 0.5).std() < 1.2, "halfway stays at full strength (no fading to grey)"


def test_live_loop_walks_with_evolve():
    walks = []

    class Rec(FilterBackend):
        async def img2img(self, image, prompt, strength, seed, palette=(), walk=0.0):
            walks.append(walk)
            return await super().img2img(image, prompt, strength, seed, palette)

    async def go():
        lv = LiveStream(Rec(), Reference("feedback"), Melter(160, 90), prompt_fn=lambda: ("sea", [], 1), size=(160, 96))
        lv._seed_frame = np.full((96, 160, 3), 90, np.uint8)
        lv.configure({"live": True, "fps": 5, "evolve": 0.5})
        await asyncio.sleep(1.0)
        lv.stop()
    asyncio.run(go())
    assert len(walks) >= 3 and walks == sorted(walks) and walks[-1] > 0.2
