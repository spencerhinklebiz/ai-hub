import asyncio
import base64
import json
import socket
from pathlib import Path

import numpy as np
import pytest

from lyricviz.fonts import BUNDLED, FontBook, name_from_file, sync_shared
from lyricviz.hub import Hub, clean_card
from lyricviz.layout import layout_card
from lyricviz.osc import OSCOut, start_osc_in
from lyricviz.render import Scene, family_of
from lyricviz.server import build_app

CASES = json.loads((Path(__file__).resolve().parents[2] / "shared" / "layout_cases.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_layout_matches_js(case):
    adv = case["advances"]
    measure = lambda t: sum(adv.get(ch, adv["default"]) for ch in t)  # noqa: E731
    r = layout_card(case["words"], case["layout"], measure, case["box"]["w"], case["box"]["h"], scale=case.get("scale", 1))
    assert [[w["i"] for w in l["words"]] for l in r["lines"]] == case["expect"]["lines"]
    assert abs(r["size"] - case["expect"]["size"]) < 1e-6
    for l, xs, y in zip(r["lines"], case["expect"]["xs"], case["expect"]["ys"]):
        assert [round(w["x"], 6) for w in l["words"]] == [round(x, 6) for x in xs]
        assert abs(l["y"] - y) < 1e-6


@pytest.fixture
def book():
    return FontBook([BUNDLED], family_of=family_of)


def test_fontbook_knows_family_and_file_names(book):
    assert book.path("Bebas Neue").name == "BebasNeue.ttf"
    assert book.path("Playfair Display").name == "PlayfairDisplay.ttf"
    assert book.path("nope") is None
    assert name_from_file("My-Font_Bold.ttf") == "My Font Bold"


def test_render_word_card_transparent(book):
    sc = Scene(640, 360, book)
    sc.set_style({"bg": "transparent", "anim": "none"})
    img = sc.render()
    assert img.shape == (360, 640, 4) and img[..., 3].max() == 0
    sc.show_card({"id": 1, "layout": "word", "font": "Anton", "words": [{"text": "fire", "emph": False}]})
    img = sc.render(sc.shown_at + 1)
    a = img[..., 3]
    ys, xs = np.nonzero(a > 128)
    assert len(xs) > 2000
    # centred and big: the word spans most of the frame width or height
    assert abs((xs.min() + xs.max()) / 2 - 320) < 20
    assert (xs.max() - xs.min()) > 300 or (ys.max() - ys.min()) > 200
    assert (img[a == 255][:, :3] == 255).all()  # straight alpha white text


def test_render_build_reveal_and_accent(book):
    sc = Scene(640, 360, book, background="follow")
    sc.set_style({"bg": "black", "anim": "none", "reveal": "build", "accent": "#ff0000"})
    card = {"id": 2, "layout": "phrase", "font": "Inter", "words": [{"text": "we", "emph": False}, {"text": "burn", "emph": True}]}
    sc.show_card(card)
    t = sc.shown_at + 1
    assert sc.render(t)[..., :3].max() == 0, "nothing sung yet"
    sc.set_word(1)
    img = sc.render(sc.changed_at + 1)
    red = (img[..., 2] > 200) & (img[..., 1] < 60)
    assert red.sum() > 200, "hook word in the accent colour"
    sc.show_card({**card, "font": "Font That Doesn't Exist"})
    sc.set_word(1)
    assert sc.render(sc.changed_at + 1)[..., :3].max() > 0, "unknown font falls back to Anton"


def test_ndi_background_stays_transparent_unless_follow(book):
    sc = Scene(64, 36, book)
    sc.set_style({"bg": "black"})
    assert sc.render()[..., 3].max() == 0


def test_clean_card_rejects_junk():
    assert clean_card({"words": "x"}) is None
    c = clean_card({"id": 3, "layout": "weird", "words": [{"text": "hi"}, {"text": " "}, 5]})
    assert c["layout"] == "phrase" and [w["text"] for w in c["words"]] == ["hi"]


def _free_udp_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_osc_card_to_plugin_and_commands_back(book, tmp_path):
    async def go():
        plugin = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        plugin.bind(("127.0.0.1", 0))
        plugin.setblocking(False)
        pport = plugin.getsockname()[1]
        osc = OSCOut([("127.0.0.1", pport)])
        hub = Hub(scene=None, osc=osc, fontbook=book, font_dir=tmp_path)
        got = []

        class FakeWS:
            async def send_str(self, s):
                got.append(json.loads(s))
        await hub.join(FakeWS(), "control")
        await hub.from_control({"type": "card", "card": {"id": 7, "layout": "word", "font": "Anton", "words": [{"text": "HOLD", "emph": True}]}})
        loop = asyncio.get_running_loop()
        data = await asyncio.wait_for(loop.sock_recv(plugin, 2048), 2)
        assert data.startswith(b"/lyric/card\x00") and b"HOLD" in data and b"Anton" in data and b"word" in data
        in_port = _free_udp_port()
        transport = await start_osc_in(hub, host="127.0.0.1", port=in_port)
        from pythonosc.udp_client import SimpleUDPClient
        c = SimpleUDPClient("127.0.0.1", in_port)
        c.send_message("/lyric/next", 1.0)
        c.send_message("/lyric/next", 0.0)  # button release: ignored
        c.send_message("/lyric/font", "Monoton")
        c.send_message("/lyric/style/size", 0.5)
        c.send_message("/lyric/song/next", 1.0)
        c.send_message("/lyric/hide", 1.0)
        c.send_message("/lyric/hide", 0.0)  # release
        c.send_message("/lyric/hide/set", 0)
        c.send_message("/lyric/clean", "mask")
        await asyncio.sleep(0.2)
        transport.close()
        cmds = [(m["cmd"], m.get("value"), m.get("key")) for m in got]
        assert cmds == [("next", None, None), ("font", "Monoton", None), ("style", 0.5, "size"), ("nextSong", None, None),
                        ("hide", None, None), ("hide", 0, None), ("clean", "mask", None)]
        plugin.close()
    asyncio.run(go())


def test_font_upload_is_saved_for_plugin(book, tmp_path):
    hub = Hub(fontbook=book, font_dir=tmp_path)
    data = (BUNDLED / "Righteous.ttf").read_bytes()
    hub.add_font({"name": "My Font", "file": "My_Font.ttf", "data": base64.b64encode(data).decode()})
    assert (tmp_path / "My-Font.ttf").read_bytes() == data
    assert book.path("my font") == tmp_path / "My-Font.ttf"
    hub.add_font({"name": "Evil", "data": base64.b64encode(b"<script>").decode()})
    assert not (tmp_path / "Evil.ttf").exists()


def test_sync_shared_copies_bundled_fonts(tmp_path):
    d = sync_shared(tmp_path / "Fonts")
    assert (d / "Anton.ttf").exists() and len(list(d.glob("*.ttf"))) == 16


def test_websocket_relay_control_to_output(aiohttp_client=None):
    from aiohttp.test_utils import TestClient, TestServer

    async def go():
        hub = Hub()
        client = TestClient(TestServer(build_app(hub)))
        await client.start_server()
        try:
            r = await client.get("/api/info")
            assert (await r.json())["app"] == "lyricviz-bridge"
            r = await client.get("/")
            assert "Lyric Visualizer" in await r.text()
            r = await client.get("/js/layout.js")
            assert r.status == 200
            ctl = await client.ws_connect("/ws")
            await ctl.send_json({"type": "hello", "role": "control"})
            await ctl.send_json({"type": "style", "style": {"bg": "black"}})
            await asyncio.sleep(0.05)
            out = await client.ws_connect("/ws")
            await out.send_json({"type": "hello", "role": "output"})
            first = await asyncio.wait_for(out.receive_json(), 2)
            assert first == {"type": "style", "style": {"bg": "black"}}, "late outputs catch up"
            await ctl.send_json({"type": "card", "card": {"id": 1, "layout": "word", "font": "Anton", "words": [{"text": "hey"}]}})
            m = await asyncio.wait_for(out.receive_json(), 2)
            assert m["type"] == "card" and m["card"]["words"][0]["text"] == "hey"
            # outputs can't drive the show
            await out.send_json({"type": "clear"})
            await asyncio.sleep(0.05)
            assert hub.state["card"] is not None
            await ctl.close(); await out.close()
        finally:
            await client.close()
    asyncio.run(go())


MOTION = json.loads((Path(__file__).resolve().parents[2] / "shared" / "motion_cases.json").read_text())


def test_motion_matches_web():
    from lyricviz.motion import card_motion, rand01
    for r in MOTION["rand"]:
        assert rand01(r["seed"]) == pytest.approx(r["r"], abs=1e-12)
    for c in MOTION["cards"]:
        e = c["expect"]
        assert card_motion(c["id"], c["layout"], "kinetic") == pytest.approx((e["scale"], e["dx"], e["dy"], e["rot"]), abs=1e-12)
    assert card_motion(5, "word", "center") == (1.0, 0.0, 0.0, 0.0)


def test_kinetic_render_moves_the_words(book):
    sc = Scene(320, 180, fontbook=book)
    card = {"id": 2, "layout": "word", "font": "Anton", "words": [{"text": "FIRE"}]}
    frames = []
    for motion in ("center", "kinetic"):
        sc.set_style({"bg": "transparent", "anim": "none", "motion": motion})
        sc.show_card(card)
        frames.append(sc.render())
    assert frames[0][..., 3].max() > 0 and frames[1][..., 3].max() > 0
    assert not np.array_equal(frames[0], frames[1])
