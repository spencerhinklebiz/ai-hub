"""Lightkey by name over OSC, and parsing what people paste in."""
import socket

from pythonosc.osc_message import OscMessage

from ldvj.outputs import Router, lightkey_address, parse_lightkey_address


def _udp():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(2)
    return s


def test_lightkey_cues_by_name_with_explicit_on_and_off(profile):
    s = _udp()
    profile.outputs["osc"] = {"lightkey": {"host": "127.0.0.1", "port": s.getsockname()[1]}}
    profile.outputs["lightkey"] = {"via": "osc"}
    r = Router(profile)
    cue = profile.cue("stage_party")
    cue.lightkey = {"cue": "Stage Party Mode", "page": "*"}
    r.fire(cue)
    r.release(cue)
    a, b = OscMessage(s.recv(1024)), OscMessage(s.recv(1024))
    assert a.address == "/live/*/cue/Stage_Party_Mode/activate" and a.params == []
    assert b.address == "/live/*/cue/Stage_Party_Mode/deactivate"     # off is off, never a toggle


def test_piano_effects_and_pulses_also_go_by_name(profile):
    r = Router(profile, dry_run=True)
    r.release(profile.cue("lk_blackout"))
    assert r.log[0]["sent"] == ["OSC lightkey /live/*/cue/BLACKOUT/deactivate"]


def test_addresses():
    assert lightkey_address({"cue": "Big Look", "page": "Main Page"}, "activate") == "/live/Main_Page/cue/Big_Look/activate"
    assert lightkey_address({"palette": "Movers/Colors/Deep Blue"}, "deactivate") == "/palette/Movers/Colors/Deep_Blue/deactivate"


def test_pasting_a_copied_address_or_a_name():
    assert parse_lightkey_address("/live/Main_Page/cue/Strobe_Hit/activate") == {"page": "Main_Page", "cue": "Strobe Hit"}
    assert parse_lightkey_address("/live/Main/frame/2/cue/Wash_Party/activate") == {"page": "Main", "cue": "Wash Party"}
    assert parse_lightkey_address("Stage Baseline") == {"page": "*", "cue": "Stage Baseline"}
    assert parse_lightkey_address("") is None


# ---------------------------------------------------------------- two-way
import asyncio  # noqa: E402
import json  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from http.server import BaseHTTPRequestHandler, HTTPServer  # noqa: E402

from ldvj.connect import (  # noqa: E402
    FeedbackState,
    OscInput,
    ResolumeAPI,
    osc_to_command,
    parse_composition,
    playing_now,
    resolume_cues_from_layers,
    save_assignments,
)

COMP = {"layers": [
    {"name": {"value": "Backgrounds"}, "clips": [
        {"name": {"value": "Nebula slow"}, "connected": {"value": "Disconnected"}},
        {"name": {"value": "Grid pulse"}, "connected": {"value": "Connected"}},
        {"name": {"value": "Laser storm"}, "connected": {"value": 1}},
        {"name": {"value": ""}, "connected": {"value": "Empty"}}]},
    {"name": {"value": "Camera"}, "clips": [{"name": {"value": "Cam 1"}, "connected": {"value": 3}}]},
    {"name": {"value": "Top hits"}, "clips": [
        {"name": {"value": "White blinder"}, "connected": {"value": "Disconnected"}},
        {"name": {"value": "Strobe"}, "connected": {"value": "Disconnected"}},
        {"name": {"value": "Blackout"}, "connected": {"value": "Disconnected"}}]}]}


def test_osc_commands_into_the_assistant():
    assert osc_to_command("/ldvj/drop_now", []) == {"cmd": "drop_now"}
    assert osc_to_command("/ldvj/drop_in", [4]) == {"cmd": "drop", "bars": 4}
    assert osc_to_command("/ldvj/nudge", [-5.0]) == {"cmd": "nudge_ms", "ms": -5.0}
    assert osc_to_command("/ldvj/mode", ["opener"]) == {"cmd": "mode", "mode": "opener"}
    assert osc_to_command("/ldvj/nope", []) is None and osc_to_command("/other/drop_now", []) is None


def test_osc_input_listens_for_real():
    from pythonosc.udp_client import SimpleUDPClient
    got = []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv = OscInput(port, got.append, host="127.0.0.1")
    try:
        SimpleUDPClient("127.0.0.1", port).send_message("/ldvj/build_now", [])
        SimpleUDPClient("127.0.0.1", port).send_message("/ldvj/size", 5)
        t0 = time.time()
        while len(got) < 2 and time.time() - t0 < 2:
            time.sleep(0.02)
        assert got == [{"cmd": "build_now"}, {"cmd": "drop_size", "size": 5}]
    finally:
        srv.close()


def test_reading_resolume():
    layers = parse_composition(COMP)
    assert [layer["name"] for layer in layers] == ["Backgrounds", "Camera", "Top hits"]
    assert playing_now(layers) == {1: "Grid pulse", 2: "Cam 1"}
    assert layers[0]["clips"][3]["empty"]


def test_building_resolume_cues_from_whats_there():
    cues = resolume_cues_from_layers(parse_composition(COMP), 1, {"blinder": 1, "strobe": 2, "blackout": 3}, 3)
    bg = [c for c in cues if c["group"] == "res_bg"]
    assert [c["energy"] for c in bg] == [1, 3, 5]                     # gentle -> peak, in clip order
    assert bg[1]["on"][0]["osc"]["address"] == "/composition/layers/1/clips/2/connect"
    top = {c["id"]: c for c in cues if c["group"] == "res_top"}
    assert top["res_blackout"]["on"][0]["osc"]["off_args"] == [0]    # piano: let go with 0
    assert "blackout" in top["res_blackout"]["tags"]


def test_saving_assignments(tmp_path, profile):
    from conftest import ROOT

    from ldvj.profile import load_profile
    out = save_assignments(ROOT / "profiles" / "default.yaml", tmp_path / "my-rig.yaml",
                           {"stage_party": {"page": "*", "cue": "Stage PARTY"}, "col_amber": None},
                           resolume_cues_from_layers(parse_composition(COMP), 1, {"blinder": 1}, 3))
    p = load_profile(out)
    assert p.cue("stage_party").lightkey == {"page": "*", "cue": "Stage PARTY"}
    assert p.cue("col_amber").lightkey is None
    assert p.cue("bg_3").name == "BG: Laser storm" and p.cue("res_blinder") is not None
    assert p.cue("res_strobe") is None                                # not chosen, so not there
    assert p.replaces("lk_color") and p.cue("stage_party").on      # everything else kept


def test_lightkey_feedback_keeps_the_picture_true(profile):
    from ldvj.engine import Engine
    e = Engine(profile, dry_run=True)
    e.director.active["lk_moves"] = (profile.cue("move_slow"), 0)
    # Lightkey says the fast fan went on (ch3 note 38) and the slow sweep went off
    e._on_feedback({"type": "note_on", "channel": 2, "note": 38, "velocity": 127})
    assert e.director.active["lk_moves"][0].id == "move_fan"
    e._on_feedback({"type": "note_on", "channel": 2, "note": 38, "velocity": 0})
    assert "lk_moves" not in e.director.active
    assert FeedbackState(profile).handle({"type": "control_change"}) is None


def _fake_resolume():
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps(COMP).encode()
            self.send_response(200 if self.path == "/api/v1/composition" else 404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_setup_endpoints(profile, tmp_path, monkeypatch):
    from aiohttp.test_utils import TestClient, TestServer

    from ldvj import server as srv_mod
    from ldvj.engine import Engine
    monkeypatch.setattr(srv_mod, "MY_RIG", tmp_path / "my-rig.yaml")
    fake = _fake_resolume()

    async def go():
        eng = Engine(profile, dry_run=True)
        eng.resolume = ResolumeAPI("127.0.0.1", fake.server_address[1])
        from conftest import ROOT
        eng.profile_path = str(ROOT / "profiles" / "default.yaml")
        client = TestClient(TestServer(srv_mod.make_app(eng)))
        await client.start_server()
        try:
            j = await (await client.get("/api/setup")).json()
            assert j["via"] == "osc" and any(r["id"] == "stage_party" for r in j["rows"])
            t = await (await client.post("/api/setup/test", json={"cue": "stage_party",
                                                                  "text": "/live/Main/cue/Stage_Fun/activate",
                                                                  "seconds": 0.05})).json()
            assert t["sent"] == ["OSC lightkey /live/Main/cue/Stage_Fun/activate"]
            await asyncio.sleep(0.1)
            assert eng.router.log[0]["kind"] == "off"                 # let go after the test
            layers = (await (await client.get("/api/resolume/layers")).json())["layers"]
            assert layers[0]["name"] == "Backgrounds"
            saved = await (await client.post("/api/setup/save", json={
                "lightkey": {"stage_party": "Stage Fun"},
                "resolume": {"bg_layer": 1, "top_layer": 3, "top": {"blinder": 1, "blackout": 3}}})).json()
            assert saved["saved"].endswith("my-rig.yaml")
            assert eng.profile.cue("stage_party").lightkey == {"page": "*", "cue": "Stage Fun"}
            assert eng.profile.cue("bg_2").name == "BG: Grid pulse"   # in use without a restart
        finally:
            await client.close()
            fake.shutdown()
    asyncio.run(go())


def test_status_goes_out_over_osc(profile):
    s = _udp()
    profile.outputs["osc"] = {"status": {"host": "127.0.0.1", "port": s.getsockname()[1]}}
    from ldvj.engine import Engine
    e = Engine(profile)
    e._send_status(e.clock.position(5))
    got = {}
    for _ in range(5):
        m = OscMessage(s.recv(1024))
        got[m.address] = m.params[0]
    assert got["/ldvj/status/position"] == "2.2" and got["/ldvj/status/song"] == "no song"
    e.stop()


def test_one_bad_block_never_stops_the_show(profile):
    from ldvj.engine import Engine

    class Boom:
        follow_audio = True
        calls = 0

        def feed(self, block, t0):
            Boom.calls += 1
            if Boom.calls == 1:
                raise ValueError("bad block")
            return []
    e = Engine(profile, dry_run=True)
    e.analyzer = Boom()
    e.running = True
    import numpy as np
    e.q.put((np.zeros(512, dtype="float32"), 0.0))
    e.q.put((np.zeros(512, dtype="float32"), 0.01))
    t = threading.Thread(target=e._analysis_loop, daemon=True)
    t.start()
    time.sleep(0.5)
    e.running = False
    assert Boom.calls == 2 and e.errors == 1          # it logged the first and carried on


def test_fingerprint_survives_a_meter_change():
    import numpy as np

    from ldvj.songid import SongTracker
    s = SongTracker()
    s.new_song(0)
    for bar in range(40):
        n = 32 if bar < 20 else 24                      # 4/4 rhythm vectors, then 3/4 ones
        s.on_bar(bar, np.ones(12), np.random.default_rng(bar).random(n), np.ones(8), True)


def test_all_off_resets_the_rig(profile):
    from ldvj.engine import Engine
    e = Engine(profile, dry_run=True)
    e.director.active["lk_color"] = (profile.cue("col_red"), 0)
    e.command({"cmd": "all_off"})
    sent = [x for l in e.router.log for x in l["sent"]]
    assert "OSC lightkey /live/*/cue/Red/deactivate" in sent                # every Lightkey cue off by name
    assert any("/composition/layers/4/clips/3/connect [0]" in x for x in sent)   # Resolume piano clips let go
    assert any(x.startswith("MIDI cc ch2 #123") for x in sent)              # all notes off
    assert not e.director.active
    assert osc_to_command("/ldvj/all_off", []) == {"cmd": "all_off"}


def test_matching_pasted_names_to_cues(profile):
    from ldvj.connect import match_names
    rows = [{"id": c.id, "name": c.name, "group": c.group, "lightkey": (c.lightkey or {}).get("cue")}
            for c in profile.cues if c.group.startswith("lk_")]
    pasted = ["STAGE - Party Mode", "Stage base fade", "Washes PARTY", "/live/Main/cue/Movers_Party/activate",
              "Colour RED", "Blinders Party!!", "All Blackout", "Totally unrelated thing"]
    m = match_names(rows, pasted)
    assert m["stage_party"]["name"] == "STAGE - Party Mode"
    assert m["stage_base"]["name"] == "Stage base fade"
    assert m["wash_party"]["name"] == "Washes PARTY"
    assert m["mover_party"]["name"] == "/live/Main/cue/Movers_Party/activate"
    assert m["col_red"]["name"] == "Colour RED"
    assert m["blind_party"]["name"] == "Blinders Party!!"
    assert m["lk_blackout"]["name"] == "All Blackout"
    assert "Totally unrelated thing" not in {v["name"] for v in m.values()}
    assert len({v["name"] for v in m.values()}) == len(m)            # one name per cue


def test_reading_names_out_of_a_keyed_archive():
    import plistlib

    from ldvj.connect import names_from_lightkey_project
    archive = {"$archiver": "NSKeyedArchiver", "$version": 100000, "$top": {"root": plistlib.UID(1)},
               "$objects": ["$null", {"$class": plistlib.UID(4), "name": plistlib.UID(2)}, "Stage Party",
                            "Washes Base", {"$classname": "LXCue", "$classes": ["LXCue", "NSObject"]},
                            "NSMutableArray", "6F9619FF-8B86-D011-B42D-00CF4FC964FF", "/Users/x/Show.lightkeyproj",
                            "Blinders: hit"]}
    names = names_from_lightkey_project(plistlib.dumps(archive, fmt=plistlib.FMT_BINARY))
    assert names == ["Stage Party", "Washes Base", "Blinders: hit"]
    assert names_from_lightkey_project(b"not a plist") == []
