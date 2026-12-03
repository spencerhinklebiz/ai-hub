"""Building the rig from your own Lightkey layout (the frames read off a screenshot)."""
import asyncio
import json
from pathlib import Path

from ldvj.profile import load_profile
from ldvj.rigbuild import build_rig, save_rig

ROOT = Path(__file__).resolve().parent.parent
FRAMES = json.loads((Path(__file__).parent / "lightkey_layout.json").read_text())   # a real Live view


def _by_name(plan):
    return {c["name"]: (g, c) for g in plan["groups"] for c in g["cues"]}


def test_exactly_your_cues_no_more_no_fewer():
    plan = build_rig(FRAMES)
    names = [c["name"] for g in plan["groups"] for c in g["cues"]]
    want = [c["name"] for f in FRAMES for c in f["cues"]]
    assert sorted(names) == sorted(want)
    ids = [c["id"] for g in plan["groups"] for c in g["cues"]]
    assert len(set(ids)) == len(ids)


def test_each_cue_gets_the_job_its_name_and_frame_say():
    by = _by_name(build_rig(FRAMES))
    mode = lambda n: by[n][0]["mode"]                     # noqa: E731
    energy = lambda n: by[n][1]["energy"]                 # noqa: E731
    tags = lambda n: by[n][1]["tags"]                     # noqa: E731
    # baselines are the calm looks, party the bigger ones; numbered parties ramp up
    assert energy("Specials Baseline") == 1 and "waiting" in tags("Specials Baseline")
    assert energy("Party") <= energy("Party 2") <= energy("Party 3") <= energy("Party 4") and energy("Party 4") >= 4
    assert mode("Tube-Base") == "look" and mode("Specials Baseline") == "look"
    # floods, blinders and movers layer in with the energy instead of all being up from the start
    assert {mode("Flood-Base"), mode("Blinders"), mode("Movers-Party")} == {"layer"}
    assert energy("Blinders") > energy("Tube-blinder-Base") >= 3
    # colours: cool for the calm parts, white saved for the drop
    assert mode("White") == "look" and energy("White") == 5 and energy("BluePurple") == 1
    # the effects frame mixes chases (a layer) with global trips (big drop looks)
    assert by["Chase1"][0]["id"] != by["Global-Trip"][0]["id"]
    assert mode("Chase3") == "layer" and tags("Global-Trip 3") == ["drop"]
    # mover FX: positions are always one (calm), flyovers are movement that comes in
    assert mode("Position-Inside") == "look" and mode("Flyover2") == "layer"
    # globals: blinder hits for drops, blackouts before them, the Blackout button, strikes
    assert mode("Blinders2") == "accent" and tags("Blinders2") == ["drop_hit"]
    assert tags("Drama-Blackout") == ["pre_drop"] and tags("Blackout") == ["blackout"]
    assert tags("Left Special") == ["strike"] and by["Left Special"][1]["pulse_beats"]


def test_layers_come_in_floods_first_blinders_and_big_looks_last():
    order = [g["id"] for g in build_rig(FRAMES)["groups"] if g["mode"] == "layer"]
    assert order[0] == "lk_floods" and order[-1] == "lk_effects_big"
    assert order.index("lk_blinders") > order.index("lk_effects_chases")


def test_saved_rig_keeps_resolume_and_drives_lightkey_by_name(tmp_path):
    out = save_rig(build_rig(FRAMES), ROOT / "profiles" / "default.yaml", tmp_path / "my-rig.yaml")
    p = load_profile(out)
    lk = [c for c in p.cues if c.group.startswith("lk_")]
    assert len(lk) == sum(len(f["cues"]) for f in FRAMES)
    assert all(c.lightkey == {"cue": c.name} for c in lk)
    assert any(c.group == "res_bg" for c in p.cues)            # Resolume carried over
    assert p.outputs["lightkey"]["via"] == "osc"
    assert p.group_mode("lk_globals_accents") == "accent" and p.replaces("lk_washes")


def test_the_show_builds_up_on_your_rig(tmp_path):
    from ldvj.analysis import GROOVE, INTRO, StructureState
    from ldvj.clock import BeatClock
    from ldvj.director import Director
    p = load_profile(save_rig(build_rig(FRAMES), ROOT / "profiles" / "default.yaml", tmp_path / "r.yaml"))
    clock = BeatClock(128, anchor=0.0)
    d = Director(p, clock, "headliner")
    d.start_set(-10000)
    d.on_section(INTRO, 0, clock.position(0), StructureState(section=INTRO, energy=0.2), 0)
    on = {g: c.name for g, (c, _) in d.active.items() if g.startswith("lk_")}
    assert on["lk_washes"] == "Specials Baseline" and on["lk_stage"] == "Tube-Base"
    assert not any(g in on for g in ("lk_blinders", "lk_effects_chases", "lk_effects_big"))
    d.on_section(GROOVE, 8, clock.position(32), StructureState(section=GROOVE, energy=1.0), 0)
    assert len(d._layers_on()) <= 2


def test_rig_endpoints(profile, monkeypatch, tmp_path):
    from aiohttp.test_utils import TestClient, TestServer

    from ldvj import server as srv_mod
    from ldvj.engine import Engine
    monkeypatch.setattr(srv_mod, "MY_RIG", tmp_path / "my-rig.yaml")

    async def go():
        eng = Engine(profile, dry_run=True)
        client = TestClient(TestServer(srv_mod.make_app(eng)))
        await client.start_server()
        try:
            plan = await (await client.post("/api/setup/rig/preview", json={"frames": FRAMES})).json()
            assert plan["groups"]
            j = await (await client.post("/api/setup/rig/save", json={"plan": plan})).json()
            assert j["cues"] == sum(len(f["cues"]) for f in FRAMES)
            assert (tmp_path / "my-rig.yaml").exists()
            assert eng.profile.cue("globals_blackout") is not None
            r = await client.post("/api/setup/rig/save", json={"plan": {}})
            assert r.status == 400
        finally:
            await client.close()
    asyncio.run(go())
