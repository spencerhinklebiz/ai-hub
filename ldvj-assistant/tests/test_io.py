import asyncio
import io
import json
import socket

import soundfile as sf
from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer
from pythonosc.osc_message import OscMessage

from ldvj.engine import Engine
from ldvj.outputs import Router
from ldvj.server import make_app
from ldvj.synth import make_track


def test_osc_reaches_resolume(profile):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(2)
    profile.outputs = {"osc": {"resolume": {"host": "127.0.0.1", "port": sock.getsockname()[1]}}}
    r = Router(profile)
    r.fire(profile.cue("bg_4"), "test")
    msg = OscMessage(sock.recv(1024))
    assert msg.address == "/composition/layers/1/clips/4/connect"
    assert msg.params == [1]
    assert r.log[0]["sent"] == ["OSC resolume /composition/layers/1/clips/4/connect [1]"]


def test_router_release_sends_note_off(profile):
    profile.outputs["lightkey"] = {"via": "midi"}
    r = Router(profile, dry_run=True)
    r.release(profile.cue("chase_fast"), "x")        # a piano chase: let go
    assert r.log[0]["sent"] == ["MIDI note_off ch4 note 38 vel 0"]


def test_server_commands_state_and_timecode(profile):
    async def go():
        eng = Engine(profile, mode="headliner", dry_run=True, demo="synth")
        client = TestClient(TestServer(make_app(eng)))
        await client.start_server()
        try:
            info = await (await client.get("/api/info")).json()
            assert len(info["cues"]) == len(profile.cues)
            ws = await client.ws_connect("/ws")
            await ws.send_str(json.dumps({"cmd": "mode", "mode": "copilot"}))
            await ws.send_str(json.dumps({"cmd": "drop_next", "size": 4}))
            await ws.send_str(json.dumps({"cmd": "fire", "cue": "res_blinder"}))
            state = None
            for _ in range(20):
                m = json.loads((await ws.receive()).data)
                if m["type"] == "state":
                    state = m["state"]
                    if state["director"]["mode"] == "copilot" and state["drop"]:
                        break
            assert state["director"]["mode"] == "copilot"
            assert state["drop"]["requested"] and state["drop"]["size"] == 4
            assert any(l["cue"] == "res_blinder" for l in state["log"])
            await ws.send_str(json.dumps({"cmd": "nope"}))
            m = json.loads((await ws.receive()).data)
            while m["type"] == "state":
                m = json.loads((await ws.receive()).data)
            assert "unknown command" in m["error"]
            await ws.close()

            y, sr, _ = make_track(layout=(("groove", 8), ("build", 8), ("drop", 8)))
            buf = io.BytesIO()
            sf.write(buf, y, sr, format="WAV")
            fd = FormData()
            fd.add_field("mode", "headliner")
            fd.add_field("file", buf.getvalue(), filename="my song.wav", content_type="audio/wav")
            res = await (await client.post("/api/timecode", data=fd)).json()
            assert abs(res["bpm"] - 128) < 0.1 and res["cues"]
            got = await client.get(res["files"]["midi"])
            assert got.status == 200 and (await got.read())[:4] == b"MThd"
        finally:
            await client.close()
            eng.stop()
    asyncio.run(go())


def test_profile_keeps_on_and_off_keys(profile):
    # YAML 1.1 would turn `on:` into True and every cue would send nothing
    assert all(c.on for c in profile.cues)
    assert profile.cue("blind_party").on == [{"midi": {"note": 39, "ch": 2}}]
