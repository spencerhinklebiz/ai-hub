import socket

from isv_surround import osc
from isv_surround.lightsync import LightSync


def test_osc_roundtrip():
    pkt = osc.encode("/isv/surround/chase", 3, 1, "rearL", 0.5, -0.25)
    [(addr, args)] = osc.decode(pkt)
    assert addr == "/isv/surround/chase"
    assert args[:3] == [3, 1, "rearL"]
    assert abs(args[3] - 0.5) < 1e-6 and abs(args[4] + 0.25) < 1e-6


def test_events_go_out_as_osc():
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.settimeout(1.0)
    port = rx.getsockname()[1]
    ls = LightSync({"osc_targets": [{"name": "t", "host": "127.0.0.1", "port": port, "on": True}],
                    "midi_out": "", "midi_in": ""}, lambda c: None)
    ls.handle_event({"type": "beat", "in_bar": 1, "beat": 8, "bpm": 126.0})
    ls.handle_event({"type": "drop"})
    a = osc.decode(rx.recv(1024))[0]
    b = osc.decode(rx.recv(1024))[0]
    assert a[0] == "/isv/surround/beat" and a[1][:2] == [1, 8]
    assert b[0] == "/isv/surround/drop"


def test_incoming_osc_becomes_engine_commands():
    got = []
    ls = LightSync({"osc_targets": [], "midi_out": "", "midi_in": ""}, got.append)
    ls.handle_osc("/isv/surround/trigger", ["flyby.fire"])
    ls.handle_osc("/isv/surround/set", ["orbit.feedback", 0.7])
    ls.handle_osc("/isv/surround/beat", [1, 128.0])
    assert got[0] == {"t": "trigger", "fx": "flyby", "a": "fire"}
    assert got[1] == {"t": "set", "k": "orbit.feedback", "v": 0.7}
    assert got[2]["t"] == "ext_beat" and got[2]["bpm"] == 128.0
