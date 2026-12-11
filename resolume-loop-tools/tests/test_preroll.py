"""Autopilot Early against a stand-in Resolume webserver whose clips play in real time."""
import json
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from rlt.preroll import Config, Resolume, Watcher, autopilot_action, pick_target, probe


class FakeResolume:
    """One layer, clips of `lengths` seconds; position in ms like Resolume's ParamRange."""

    def __init__(self, lengths, fade=1.0, speed=1.0, autopilot="Next", playing=0):
        self.lengths, self.fade, self.speed, self.autopilot = lengths, fade, speed, autopilot
        self.playing, self.started = playing, time.monotonic()
        self.connects = []
        self.lock = threading.Lock()

    def layer(self):
        with self.lock:
            el = (time.monotonic() - self.started) * self.speed
            clips = []
            for i, L in enumerate(self.lengths):
                clip = {"name": {"value": f"clip {i + 1}"},
                        "connected": {"value": "Connected" if i == self.playing else "Disconnected"},
                        "transport": {"position": {"value": (el % L) * 1000 if i == self.playing else 0.0,
                                                   "min": 0, "max": L * 1000},
                                      "controls": {"playdirection": {"value": ">"}}}}
                if self.autopilot:
                    clip["autopilot"] = {"target": {"value": self.autopilot,
                                                    "options": ["Off", "Previous", "Next", "Random", "First", "Last"]}}
                clips.append(clip)
            clips.append({"name": {"value": ""}, "connected": {"value": "Empty"}})
            return {"name": {"value": "BG"}, "transition": {"duration": {"value": self.fade}}, "clips": clips}

    def connect(self, clip):
        with self.lock:
            self.connects.append((time.monotonic() - self.started, clip))
            self.playing, self.started = clip - 1, time.monotonic()

    def serve(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, obj):
                b = json.dumps(obj).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                if self.path == "/api/v1/composition/layers/1":
                    self._json(fake.layer())
                elif self.path == "/api/v1/composition":
                    self._json({"layers": [fake.layer()]})
                else:
                    self.send_error(404)

            def do_POST(self):
                parts = self.path.split("/")
                if self.path.endswith("/connect") and parts[5] == "1":
                    fake.connect(int(parts[7]))
                    self.send_response(204)
                    self.end_headers()
                else:
                    self.send_error(404)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv


def _run(fake, seconds, **cfg):
    srv = fake.serve()
    try:
        w = Watcher(Resolume("127.0.0.1", srv.server_address[1]), Config(**cfg), log=lambda *_: None)
        w.run(until=time.monotonic() + seconds)
        return w
    finally:
        srv.shutdown()


def test_fires_next_clip_one_fade_before_the_end():
    fake = FakeResolume([3.0, 4.0, 4.0], fade=1.0)
    _run(fake, 2.4)
    assert len(fake.connects) == 1
    t, clip = fake.connects[0]
    assert clip == 2
    assert abs(t - (3.0 - 1.0 - 0.12)) < 0.12          # fade ends right as clip 1 ends


def test_follows_speed_changes():
    fake = FakeResolume([6.0, 4.0], fade=1.0, speed=2.0)   # 6 s clip at double speed = 3 s
    _run(fake, 2.4)
    t, clip = fake.connects[0]
    assert clip == 2 and abs(t - (3.0 - 1.12)) < 0.15


def test_chains_through_the_clips_and_wraps():
    fake = FakeResolume([1.6, 1.6, 1.6], fade=0.5)
    _run(fake, 3.3)                                   # moves at ~0.96 s, 1.91 s, 2.87 s
    assert [c for _, c in fake.connects] == [2, 3, 1]


def test_off_or_missing_autopilot_leaves_the_layer_alone():
    fake = FakeResolume([1.5, 2.0], fade=0.5, autopilot="Off")
    _run(fake, 1.6)
    assert fake.connects == []
    fake = FakeResolume([1.5, 2.0], fade=0.5, autopilot=None)
    _run(fake, 1.6)
    assert fake.connects == []
    fake = FakeResolume([1.5, 2.0], fade=0.5, autopilot=None)
    _run(fake, 1.6, fallback_action="next")
    assert [c for _, c in fake.connects] == [2]


def test_dry_run_triggers_nothing():
    fake = FakeResolume([1.5, 2.0], fade=0.5)
    w = _run(fake, 1.6, dry_run=True)
    assert fake.connects == [] and len(w.fired) == 1


def test_pick_target_and_autopilot_parsing():
    clips = [{"connected": {"value": "Connected"}, "name": {"value": "a"}},
             {"connected": {"value": "Empty"}},
             {"connected": {"value": "Disconnected"}, "name": {"value": "c"}}]
    assert pick_target(clips, 0, "next") == 2
    assert pick_target(clips, 0, "previous") == 2
    assert pick_target(clips, 2, "next") == 0
    assert pick_target(clips, 0, "random", random.Random(1)) == 2
    assert pick_target(clips, 2, "first") == 0
    assert autopilot_action({"autopilot": {"target": {"value": "Random Clip"}}}) == "random"
    assert autopilot_action({"transport": {"autopilot": {"value": "Off"}}}) == "off"
    assert autopilot_action({"name": {"value": "Next level"}}) is None


def test_probe_summarises_the_layer():
    fake = FakeResolume([3.0, 2.0])
    srv = fake.serve()
    try:
        text = probe(Resolume("127.0.0.1", srv.server_address[1]))
    finally:
        srv.shutdown()
    assert "Layer 1" in text and "fade=1.0" in text and "autopilot=next" in text
