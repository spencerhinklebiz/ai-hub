"""Reading cue names off a screenshot: layout grouping, the Claude reader (faked), matching, endpoint."""
import asyncio
import json
import struct
from types import SimpleNamespace

from ldvj import ocr
from ldvj.connect import match_names

PNG = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 1600, 900) + b"\x08\x06\x00\x00\x00"


def _box(text, x, y, w=90, h=14):
    return {"text": text, "x": x, "y": y, "w": w, "h": h}


# A Lightkey-ish screen: two frames side by side, tiles in rows, one label wrapped onto two lines,
# one cut off, and a few bits of the app's own interface that aren't cues.
SCREEN = [
    _box("Live", 20, 5, 40, 14), _box("128.0 BPM", 1400, 5, 80, 14),
    _box("Dimmers", 40, 60, 110, 22), _box("Colors", 700, 60, 90, 22),
    _box("Stage", 40, 110, 60), _box("Party", 42, 126, 56),            # two lines in one tile
    _box("Stage Baseline", 180, 110, 110),
    _box("Blinders Strob…", 320, 110, 120),
    _box("Washes Party", 40, 200, 100),
    _box("Deep Blue", 700, 110, 80), _box("Red", 820, 110, 30), _box("Ocean", 920, 110, 50),
]


def test_frames_titles_wrapped_labels_and_cut_off_names():
    frames = ocr.group_boxes(SCREEN)
    by = {f["title"]: [c["name"] for c in f["cues"]] for f in frames}
    assert by["Dimmers"] == ["Stage Party", "Stage Baseline", "Blinders Strob", "Washes Party"]
    assert by["Colors"] == ["Deep Blue", "Red", "Ocean"]
    assert [f["title"] for f in frames] == ["Dimmers", "Colors"]          # reading order
    cut = [c["name"] for f in frames for c in f["cues"] if c["truncated"]]
    assert cut == ["Blinders Strob"]
    names = {c["name"] for f in frames for c in f["cues"]}
    assert not names & {"Live", "128.0 BPM"}                            # the app's own words


def test_tiles_in_rows_are_not_glued_together():
    # same column, a full tile apart: two cues, not one
    frames = ocr.group_boxes([_box("Strobe", 40, 100), _box("Flash", 40, 160)])
    assert [c["name"] for c in frames[0]["cues"]] == ["Strobe", "Flash"]


def test_frame_title_gives_context_and_cut_off_names_match_their_start(profile):
    rows = [{"id": c.id, "name": c.name, "group": c.group, "lightkey": None}
            for c in profile.cues if c.group.startswith("lk_")]
    cands = ocr.flatten([{"title": "Stage", "cues": [{"name": "Party", "truncated": False}]},
                         {"title": "Washes", "cues": [{"name": "Party", "truncated": False}]}])
    m = match_names(rows, cands)
    assert m["stage_party"] == {"name": "Party", "score": m["stage_party"]["score"], "frame": "Stage"}
    assert m["wash_party"]["frame"] == "Washes"

    rows = [{"id": c.id, "name": c.name, "group": c.group, "lightkey": (c.lightkey or {}).get("cue")}
            for c in profile.cues if c.group.startswith("lk_")]
    m = match_names(rows, [{"name": "Blinders Base", "truncated": True}])
    assert m["blind_base"]["truncated"] and m["blind_base"]["score"] == 1.0


def test_flatten_takes_ellipses_off_and_drops_repeats():
    c = ocr.flatten([{"title": "A", "cues": [{"name": "Big Look...", "truncated": False},
                                             {"name": "Big Look", "truncated": False}]}])
    assert c == [{"name": "Big Look", "context": "A", "truncated": True}]


def test_picture_size_and_type():
    assert ocr.image_size(PNG) == (1600, 900)
    jpg = b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 4) + b"JF" + b"\xff\xc0" + struct.pack(">HBHH", 11, 8, 720, 1280)
    assert ocr.image_size(jpg) == (1280, 720)
    assert ocr.media_type(PNG) == "image/png" and ocr.media_type(jpg) == "image/jpeg"


class _FakeClaude:
    def __init__(self, frames, stop="end_turn"):
        self.sent = None
        out = SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=json.dumps({"frames": frames}))])

        def create(**kw):
            self.sent = kw
            return out
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=create))


def test_claude_reader_sends_the_picture_and_asks_for_frames():
    fake = _FakeClaude([{"title": "Global", "cues": [{"name": "BLINDERS", "truncated": False}]}])
    frames = ocr.claude_frames(PNG, client=fake)
    assert frames[0]["cues"][0]["name"] == "BLINDERS"
    content = fake.sent["messages"][0]["content"]
    assert content[0]["type"] == "image" and content[0]["source"]["media_type"] == "image/png"
    assert fake.sent["output_config"]["format"]["type"] == "json_schema"
    assert fake.sent["fallbacks"] == "default"


def test_claude_reader_says_when_it_was_declined():
    try:
        ocr.claude_frames(PNG, client=_FakeClaude([], stop="refusal"))
    except RuntimeError as e:
        assert "Mac reader" in str(e)
    else:
        raise AssertionError("a refusal should be reported")


def test_api_key_is_kept_out_of_the_repo(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(ocr.sys, "platform", "linux")
    ocr.save_api_key("  sk-test  ", root=tmp_path)
    assert ocr.load_api_key(root=tmp_path) == "sk-test"
    assert (tmp_path / ".anthropic-key").stat().st_mode & 0o077 == 0


def test_screenshot_endpoint(profile, monkeypatch):
    from aiohttp import FormData
    from aiohttp.test_utils import TestClient, TestServer

    from ldvj import server as srv_mod
    from ldvj.engine import Engine
    monkeypatch.setattr(ocr, "mac_available", lambda: True)
    monkeypatch.setattr(ocr, "mac_boxes", lambda data: SCREEN)

    async def go():
        client = TestClient(TestServer(srv_mod.make_app(Engine(profile, dry_run=True))))
        await client.start_server()
        try:
            fd = FormData()
            fd.add_field("reader", "auto")
            fd.add_field("file", PNG, filename="shot.png", content_type="image/png")
            j = await (await client.post("/api/setup/screenshot", data=fd)).json()
            assert j["reader"] == "mac" and j["source"] == "screenshot"
            assert j["matches"]["stage_party"]["name"] == "Stage Party"
            assert j["matches"]["wash_party"]["name"] == "Washes Party"
            assert j["truncated"] == ["Blinders Strob"]
            fd = FormData()
            fd.add_field("file", b"not a picture", filename="x.txt")
            r = await client.post("/api/setup/screenshot", data=fd)
            assert r.status == 400 and "picture" in (await r.json())["error"]
        finally:
            await client.close()
    asyncio.run(go())


def test_frames_stacked_in_rows():
    # a full-width frame under two side-by-side ones: names below it belong to it, wherever they sit
    frames = ocr.group_boxes([
        _box("Dimmers", 40, 60, 110, 22), _box("Colors", 700, 60, 90, 22),
        _box("Stage Party", 40, 110), _box("Red", 720, 110, 30),
        _box("Effects", 40, 400, 100, 22),
        _box("Strobe", 40, 450), _box("Sparkle", 760, 450),
    ])
    by = {f["title"]: [c["name"] for c in f["cues"]] for f in frames}
    assert by == {"Dimmers": ["Stage Party"], "Colors": ["Red"], "Effects": ["Strobe", "Sparkle"]}
