"""The layered Lightkey + Resolume workflow in profiles/default.yaml."""
import socket
import time

from pythonosc.osc_message import OscMessage

from ldvj.analysis import BREAKDOWN, GROOVE, StructureState
from ldvj.clock import BeatClock
from ldvj.director import Director
from ldvj.outputs import Router


def test_layers_build_up_one_at_a_time_and_let_go_in_the_breakdown(profile):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(-10000)                                    # end of set: full ceiling
    st = StructureState(section=GROOVE, energy=1.0)
    d.on_section(GROOVE, 0, clock.position(0), st, 0)
    looks = {g for g in profile.groups() if profile.group_mode(g) == "look"}
    assert looks - {"res_cam"} <= set(d.active)            # every base look is up straight away
    assert len(d._layers_on()) == 1                        # but only one layer on top, not all of them
    for phrase in range(1, 5):                             # each new phrase brings in one more
        d._look("groove", 4, phrase * 32, "new phrase")
    assert len(d._layers_on()) == d.layer_budget(4) == 3   # up to what the energy carries
    up = {g: c.id for g, (c, _) in d.active.items()}
    assert up["lk_stage"] == "stage_party"
    acts = d.on_section(BREAKDOWN, 8, clock.position(32 * 5), StructureState(section=BREAKDOWN, energy=0.2), 0)
    off = {a.cue.group for a in acts if a.kind == "off"}
    assert set(up) & {g for g in up if profile.group_mode(g) == "layer"} <= off | set(d._layers_on())
    assert len(d._layers_on()) <= d.layer_budget(2)
    assert d.active["lk_stage"][0].id == "stage_base"      # the stage goes back to its baseline fade


def test_a_big_drop_brings_everything(profile):
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(-10000)
    d.on_section(GROOVE, 0, clock.position(0), StructureState(section=GROOVE, energy=0.3), 0)
    d._fire_drop(64, StructureState(section=GROOVE, energy=1.0), 0, "drop")
    assert len(d._layers_on()) >= 4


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


def test_toggle_groups_press_again_to_turn_off(profile):
    profile.outputs["lightkey"] = {"via": "midi"}        # (the MIDI route; OSC uses activate/deactivate)
    r = Router(profile, dry_run=True)
    r.release(profile.cue("move_fan"))                      # toggle group: press it again
    assert r.log[0]["sent"] == ["MIDI note_on ch3 note 38 vel 127"]
    r.release(profile.cue("lk_blackout"))                   # piano global: let go
    assert r.log[0]["sent"] == ["MIDI note_off ch6 note 37 vel 0"]


def test_toggle_groups_lightkey_replaces_by_itself(profile):
    # switching colour or a dimmer group's baseline->party: only press the new one. Pressing the old
    # one "off" would toggle it straight back on in Lightkey.
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(-10000)
    d.on_section(BREAKDOWN, 0, clock.position(0), StructureState(section=BREAKDOWN, energy=0.2), 0)
    acts = d.on_section(GROOVE, 8, clock.position(32), StructureState(section=GROOVE, energy=1.0), 0)
    offs = {a.cue.group for a in acts if a.kind == "off"}
    assert not offs & {"lk_color", "lk_stage", "lk_washes", "lk_floods"}
    ons = {a.cue.id for a in acts if a.kind == "on"}
    assert {"stage_party", "wash_party"} <= ons
    # mover movements are plain toggles: the old one is pressed off by the assistant
    d.active["lk_moves"] = (profile.cue("move_slow"), 0)
    acts = d._look("drop", 4, 64, "drop")
    assert ("off", "move_slow") in {(a.kind, a.cue.id) for a in acts}


def test_strikes_and_pulses(profile):
    from ldvj.analysis import BUILD, DROP
    clock = BeatClock(128, anchor=0.0)
    d = Director(profile, clock, "headliner")
    d.start_set(-10000)
    d.drop_size_used = 5
    acts = []
    for b in range(64, 96):
        acts += d.on_beat(clock.position(b), StructureState(section=DROP, energy=1.0), 0)
    strikes = [a for a in acts if a.why == "drop strike"]
    assert [a.beat % 4 for a in strikes] == [0] * 8 and all(a.cue.has("strike") for a in strikes)
    assert len({a.cue.id for a in strikes}) > 1               # they rotate
    d.request_drop(128, 4)
    acts = []
    for b in range(112, 128):
        acts += d.on_beat(clock.position(b), StructureState(section=BUILD), 0)
    pulses = [a.beat for a in acts if a.why == "build pulse"]
    assert pulses == list(range(120, 128))                    # every beat of the last 2 bars


def test_pulse_lets_go_by_itself(profile):
    r = Router(profile, dry_run=True)
    r.beat_seconds = 0.02
    r.fire(profile.cue("pulse_dim"))
    time.sleep(0.1)
    assert r.log[0]["kind"] == "off" and r.log[0]["cue"] == "pulse_dim"


def test_simple_profile_still_loads():
    from conftest import ROOT

    from ldvj.profile import load_profile
    p = load_profile(ROOT / "profiles" / "simple.yaml")
    assert p.group_mode("accent") == "accent" and p.group_mode("lights") == "look"


def test_timecode_clip_presses_toggles(profile, tmp_path):
    import mido
    import soundfile as sf

    from ldvj.synth import make_track
    from ldvj.timecoder import TPB, timecode_file
    y, sr, _ = make_track(layout=(("groove", 8), ("breakdown", 8), ("build", 8), ("drop", 8)))
    sf.write(tmp_path / "s.wav", y, sr)
    _, mid, _ = timecode_file(tmp_path / "s.wav", profile, out_dir=tmp_path)
    tick, on_at, lengths = 0, {}, []
    for m in mido.MidiFile(mid).tracks[0]:
        tick += m.time
        if m.type == "note_on" and m.velocity and m.channel == 0:          # ch1: colour looks (toggle)
            on_at[m.note] = tick
        elif (m.type == "note_off" or (m.type == "note_on" and not m.velocity)) and m.channel == 0:
            lengths.append(tick - on_at.pop(m.note))
    assert lengths and all(n == TPB // 4 for n in lengths)                # short presses, not held notes


def test_copilot_tracks_toggle_presses(profile):
    from ldvj.engine import Engine
    e = Engine(profile, mode="copilot", dry_run=True)
    press = {"type": "note_on", "channel": 2, "note": 38, "velocity": 127}        # Movement: fast fan
    up = {"type": "note_off", "channel": 2, "note": 38, "velocity": 0}
    e._on_midi(press, "x")
    e._on_midi(up, "x")
    assert "move_fan" in e.director.user_open
    e._on_midi(press, "x")
    assert "move_fan" not in e.director.user_open
