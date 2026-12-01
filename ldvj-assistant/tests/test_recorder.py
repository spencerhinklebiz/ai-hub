"""Recording a set and replaying it against your corrections."""
import json
import threading
import time

from ldvj import recorder as rec_mod
from ldvj.analysis import LiveAnalyzer
from ldvj.engine import Engine
from ldvj.synth import make_track


def test_record_a_set_then_replay_it(profile, tmp_path, monkeypatch):
    monkeypatch.setattr(rec_mod, "RECORDINGS", tmp_path)
    y, sr, info = make_track(offset=0.37, layout=(("groove", 8), ("breakdown", 4), ("build", 4), ("drop", 8)))
    e = Engine(profile, dry_run=True)
    e.analyzer = LiveAnalyzer(sr, e.clock)
    e.running = True
    t = threading.Thread(target=e._analysis_loop, daemon=True)
    t.start()
    e.command({"cmd": "record"})
    assert e.recorder.on
    t0 = time.monotonic()
    step = 512
    for i in range(0, len(y), step):
        e.q.put((y[i:i + step], t0 + i / sr))
        if i == step * 300:
            while not e.q.empty():
                time.sleep(0.01)
            # the person corrects the ONE ~3.5 s in
            e.command({"cmd": "downbeat"})
    while not e.q.empty():
        time.sleep(0.01)
    time.sleep(0.2)
    e.command({"cmd": "record", "on": False})
    e.running = False
    folders = list(tmp_path.iterdir())
    assert len(folders) == 1
    f = folders[0]
    summary = json.loads((f / "summary.json").read_text())
    assert abs(summary["seconds"] - len(y) / sr) < 0.1 and summary["you"] >= 1
    lines = [json.loads(x) for x in (f / "events.jsonl").read_text().splitlines()]
    assert any(x["kind"] == "analysis" and x["event"] == "song_start" for x in lines)
    assert any(x["kind"] == "you" and x["cmd"] == "downbeat" for x in lines)
    rep = rec_mod.replay(f)
    assert rep["seconds"] == round(len(y) / sr, 1)
    assert any(x["event"] == "drop" for x in rep["timeline"])
    assert rep["summary"] == {"downbeat": 1}
    c = rep["corrections"][0]
    assert c["you"] == "downbeat" and "replay_pos" in c and abs(c["replay_beat_offset_ms"]) < 300


def test_not_recording_writes_nothing(profile, tmp_path, monkeypatch):
    monkeypatch.setattr(rec_mod, "RECORDINGS", tmp_path)
    e = Engine(profile, dry_run=True)
    e.command({"cmd": "downbeat"})
    assert list(tmp_path.iterdir()) == [] and e.recorder.status() == {"on": False}
