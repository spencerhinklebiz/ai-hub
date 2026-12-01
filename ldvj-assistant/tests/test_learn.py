"""Automated cue learning, against a pretend rig that answers over sACN."""
import asyncio
import socket
import time

from ldvj.dmxwatch import SACNMonitor, make_sacn, parse_sacn
from ldvj.engine import Engine


def test_sacn_packets_round_trip():
    levels = bytes(range(256)) * 2
    u, got = parse_sacn(make_sacn(3, levels))
    assert u == 3 and got == levels
    assert parse_sacn(b"junk" * 40) is None


def test_monitor_hears_sacn_and_sees_changes():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    mon = SACNMonitor(universes=(1,), port=port, bind="127.0.0.1")
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        tx.sendto(make_sacn(1, bytes(512)), ("127.0.0.1", port))
        time.sleep(0.2)
        a = mon.snapshot()
        tx.sendto(make_sacn(1, bytes([255] * 10) + bytes(502)), ("127.0.0.1", port))
        time.sleep(0.2)
        assert mon.live and SACNMonitor.diff(a, mon.snapshot()) == 10
    finally:
        mon.close()


class FakeRig:
    """Stands in for Lightkey + its sACN output: cues it knows light up channels."""
    def __init__(self, known):
        self.known = set(known)
        self.on = set()
        self.live = True

    def snapshot(self):
        lv = bytearray(512)
        for i, c in enumerate(sorted(self.on)):
            lv[i] = 255
        return {1: bytes(lv)}

    diff = staticmethod(SACNMonitor.diff)


def _engine_with_rig(profile, known):
    e = Engine(profile, dry_run=True)
    rig = FakeRig(known)
    e.dmx = rig
    fire, release = e.router.fire, e.router.release

    def f(cue, why="", force_midi=False):
        fire(cue, why, force_midi)
        if cue.id in rig.known:
            rig.on.add(cue.id)

    def r(cue, why="", force_midi=False):
        release(cue, why, force_midi)
        rig.on.discard(cue.id)
    e.router.fire, e.router.release = f, r
    return e, rig


def test_auto_check_marks_what_works(profile):
    async def go():
        e, rig = _engine_with_rig(profile, {"stage_party", "col_red"})
        e.director.mode = "headliner"
        e.learner.start("check", ["stage_party", "col_red", "move_fan"])
        await e.learner.task
        res = {r["id"]: r["result"] for r in e.learner.rows}
        assert res == {"col_red": "works", "stage_party": "works", "move_fan": "no change"}
        assert not rig.on                                  # everything let go afterwards
        assert e.director.mode == "headliner"               # the show is back as it was
    asyncio.run(go())


def test_auto_learn_midi_moves_on_when_the_rig_answers(profile):
    async def go():
        e, rig = _engine_with_rig(profile, set())
        e.learner.start("midi", ["stage_party", "wash_party"])
        await asyncio.sleep(1.5)
        assert e.learner.index == 0 and e.learner.rows[0]["result"] == ""
        sent = [l for l in e.router.log if l["cue"] == "stage_party" and l["kind"] == "on"]
        assert sent and sent[0]["sent"][0].startswith("MIDI note_on")   # real MIDI notes, for learning
        rig.known.add("stage_party")                       # the person clicked MIDI Learn in Lightkey
        await asyncio.sleep(1.5)
        assert e.learner.rows[0]["result"] == "works" and e.learner.index == 1
        e.learner.answer(None)                             # Next: skip the second one
        await e.learner.task
        assert e.learner.rows[1]["detail"] == "you moved on"
    asyncio.run(go())


def test_no_way_to_tell_asks_the_person(profile):
    async def go():
        e = Engine(profile, dry_run=True)
        e.learner.start("check", ["stage_party"])
        await asyncio.sleep(2.5)
        st = e.learner.status()
        assert st["waiting_for_you"] and st["confirm_by"] == "you"
        e.learner.answer(True)
        await e.learner.task
        assert e.learner.rows[0]["result"] == "works"
    asyncio.run(go())
