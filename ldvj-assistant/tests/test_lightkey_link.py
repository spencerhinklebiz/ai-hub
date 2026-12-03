"""Lightkey's tempo: LDVJ only sets it by hand when Ableton Link isn't driving it."""
from types import SimpleNamespace

from ldvj.engine import Engine


class _Rec:
    def __init__(self):
        self.sent = []

    def send_message(self, addr, val):
        self.sent.append(addr)


def _beat(profile, link_mode):
    eng = Engine(profile, dry_run=True, link_mode=link_mode)
    rec = _Rec()
    eng.router.osc["lightkey"] = rec
    eng._lightkey_beat(SimpleNamespace(is_phrase_start=True))
    return rec.sent


def test_no_manual_tempo_while_link_is_on(profile, monkeypatch):
    monkeypatch.setattr(Engine, "_struct", lambda self: SimpleNamespace(song_active=True))
    for mode in ("follow", "lead"):
        assert _beat(profile, mode) == [], mode          # /beat/tempo would put Lightkey back on manual


def test_manual_tempo_without_link(profile, monkeypatch):
    monkeypatch.setattr(Engine, "_struct", lambda self: SimpleNamespace(song_active=True))
    assert _beat(profile, "off") == ["/beat/tempo", "/beat/syncDownbeat"]
