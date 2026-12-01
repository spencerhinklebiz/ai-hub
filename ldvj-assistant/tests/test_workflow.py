"""The layered Lightkey + Resolume workflow in profiles/default.yaml."""
import socket
import time

from pythonosc.osc_message import OscMessage

from ldvj.analysis import BREAKDOWN, GROOVE, StructureState
from ldvj.clock import BeatClock
from ldvj.director import Director
from ldvj.outputs import Router


def test_chase_rides_over_the_base_and_lets_go_in_the_breakdown(profile):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(-10000)                                    # end of set: full ceiling
    acts = d.on_section(GROOVE, 0, clock.position(0), StructureState(section=GROOVE, energy=1.0), 0)
    up = {g: c.id for g, (c, _) in d.active.items()}
    assert {"lk_color", "lk_dimmer", "lk_chase", "res_bg", "res_fx"} <= set(up)
    acts = d.on_section(BREAKDOWN, 8, clock.position(32), StructureState(section=BREAKDOWN, energy=0.2), 0)
    off = {a.cue.group for a in acts if a.kind == "off" and "layer down" in a.why}
    assert {"lk_chase", "res_fx"} <= off                   # chase and audio-reactive FX let go
    assert "lk_dimmer" in d.active and "lk_chase" not in d.active   # the base dimmer stays up
    assert d.active["lk_dimmer"][0].energy <= 2


def test_camera_is_never_touched(profile):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(-10000)
    acts = []
    for b in range(0, 256):
        sec = GROOVE if (b // 64) % 2 == 0 else BREAKDOWN
        acts += d.on_beat(clock.position(b), StructureState(section=sec, energy=0.8), 0)
    acts += d.on_drop_detected(260, StructureState(section=BREAKDOWN), 0)
    assert all(a.cue.group != "res_cam" for a in acts)


def test_blackout_button_holds_lights_and_video(profile):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    on = d.set_blackout(True, 10)
    assert {a.cue.id for a in on} == {"lk_blackout", "res_blackout"}
    d.on_beat(clock.position(20), StructureState(), 0)    # still held: no auto-release
    assert {c.id for c, _ in d.accents} == {"lk_blackout", "res_blackout"}
    off = d.set_blackout(False, 30)
    assert {a.cue.id for a in off} == {"lk_blackout", "res_blackout"} and all(a.kind == "off" for a in off)


def _udp():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(2)
    return s


def test_piano_clip_sends_one_then_zero(profile):
    s = _udp()
    profile.outputs["osc"] = {"resolume": {"host": "127.0.0.1", "port": s.getsockname()[1]}}
    r = Router(profile)
    r.fire(profile.cue("res_blackout"))
    r.release(profile.cue("res_blackout"))
    a, b = OscMessage(s.recv(1024)), OscMessage(s.recv(1024))
    assert (a.address, a.params, b.params) == ("/composition/layers/4/clips/3/connect", [1], [0])


def test_fx_fades_in_and_out(profile):
    s = _udp()
    profile.outputs["osc"] = {"resolume": {"host": "127.0.0.1", "port": s.getsockname()[1]}}
    r = Router(profile)
    r.beat_seconds = 0.05                                  # 4 beats = 0.2 s
    r.fire(profile.cue("fx_react"))
    vals = []
    t0 = time.time()
    while time.time() - t0 < 1.0:
        try:
            m = OscMessage(s.recv(1024))
        except TimeoutError:
            break
        assert m.address == "/composition/layers/3/video/opacity"
        vals.append(m.params[0])
        if vals[-1] >= 1.0:
            break
    assert vals[0] == 0.0 and vals[-1] == 1.0 and vals == sorted(vals) and len(vals) > 3
    r.release(profile.cue("fx_react"))
    down = []
    while True:
        m = OscMessage(s.recv(1024))
        down.append(m.params[0])
        if down[-1] <= 0.0:
            break
    assert down[0] == 1.0 and down == sorted(down, reverse=True)


def test_toggle_release_for_lightkey(profile):
    profile.outputs["midi_release"] = "toggle"
    r = Router(profile, dry_run=True)
    r.release(profile.cue("chase_fast"))
    assert r.log[0]["sent"] == ["MIDI note_on ch3 note 39 vel 127"]


def test_simple_profile_still_loads():
    from conftest import ROOT

    from ldvj.profile import load_profile
    p = load_profile(ROOT / "profiles" / "simple.yaml")
    assert p.group_mode("accent") == "accent" and p.group_mode("lights") == "look"
