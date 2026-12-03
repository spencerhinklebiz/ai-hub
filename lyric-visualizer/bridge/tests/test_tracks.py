"""Prepared tracks: fingerprint matching, lining lyrics up, the library, and its web routes (no network, no model)."""
import asyncio
import json
import wave

import numpy as np
import pytest

from lyricviz import match, prep

R = 16000


def synth(seed, seconds=40):
    """A made-up 'track': a different chord every half second with plucky envelopes and a little noise."""
    rng = np.random.default_rng(seed)
    out = np.zeros(int(R * seconds), dtype=np.float32)
    n = int(R * 0.5)
    env = np.exp(-np.linspace(0, 6, n)).astype(np.float32)
    t = np.arange(n) / R
    for k in range(int(seconds / 0.5)):
        for f in rng.choice(np.geomspace(110, 1800, 48), size=3, replace=False):
            out[k * n:(k + 1) * n] += (np.sin(2 * np.pi * f * t) * env * rng.uniform(0.2, 0.5)).astype(np.float32)
    return out + rng.normal(0, 0.01, len(out)).astype(np.float32)


def speed(x, r):
    """Turntable-style: faster and higher."""
    return np.interp(np.arange(0, len(x) - 1, r), np.arange(len(x)), x).astype(np.float32)


@pytest.fixture(scope="module")
def tracks():
    return {f"t{i}": synth(i) for i in range(4)}


@pytest.fixture(scope="module")
def index(tracks):
    ix = match.Index()
    for k in ("t0", "t1", "t2"):
        ix.add(k, tracks[k])
    return ix


def test_recognises_track_and_position(index, tracks):
    a = tracks["t1"]
    q = a[R * 12:R * 17] + np.random.default_rng(9).normal(0, 0.05, R * 5).astype(np.float32)
    m = index.query(q)
    assert m and m.track == "t1" and abs(m.pos - 17.0) < 0.1 and m.score >= 2


def test_follows_a_dj_speed_change(index, tracks):
    fast = speed(tracks["t2"], 1.04)
    st = int(R * 20 / 1.04)
    m = index.query(fast[st:st + R * 5])
    assert m and m.track == "t2" and abs(m.rate - 1.04) < 0.011
    assert abs(m.pos - (st + R * 5) / R * 1.04) < 0.15


def test_unprepared_audio_is_not_matched(index, tracks):
    m = index.query(tracks["t3"][R * 10:R * 15])
    assert m is None or m.score < 2


def test_index_save_load_remove(index, tmp_path):
    index.save(tmp_path / "ix.npz")
    ix = match.Index.load(tmp_path / "ix.npz")
    assert ix.tracks == ["t0", "t1", "t2"] and len(ix.hashes) == len(index.hashes)
    ix.remove("t1")
    assert ix.tracks == ["t0", "t2"] and set(ix.tid.tolist()) == {0, 1}


def test_follower_keeps_a_clock(index, tracks):
    f = match.Follower(index)
    a = tracks["t0"]
    assert f.update(a[R * 5:R * 10], 100.0) == "new"
    assert abs(f.position(100.0) - 10.0) < 0.1 and abs(f.position(102.0) - 12.0) < 0.1
    assert f.update(a[R * 7:R * 12], 102.0) == "locked"
    assert f.update(a[R * 25:R * 30], 104.0) == "moved"  # the DJ jumped ahead
    assert abs(f.position(104.0) - 30.0) < 0.15


# ------------------------------------------------------------------ lyrics
def test_parse_lyrics_plain_and_lrc():
    lines = prep.parse_lyrics("[ar:Someone]\n[Chorus]\nHello there\n\n(x2)\nSecond line")
    assert [l["text"] for l in lines] == ["Hello there", "Second line"]
    lrc = prep.parse_lyrics("[00:12.50]First\n[00:15.00][01:15.00]Again\n[00:20.00]")
    assert [(l["t"], l["text"]) for l in lrc] == [(12.5, "First"), (15.0, "Again"), (75.0, "Again")]


def test_align_keeps_repeated_choruses_in_order():
    chorus = "give me the same give me the same"
    lyr = [{"text": t, "t": None} for t in ["verse one words here", chorus, "verse two other words", chorus]]
    ref = prep.lines_to_words(lyr)
    # heard: everything, but the first chorus is badly misheard and there's chatter before the song
    heard_text = "yeah ok verse one words here gimme the sane give me same verse two other words give me the same give me the same".split()
    hyp = [(1.0 + i * 0.5, 1.3 + i * 0.5, w) for i, w in enumerate(heard_text)]
    words = prep.align(ref, hyp)["words"]
    second_chorus = [w for w in words if w["line"] == 3]
    assert second_chorus[0]["t"] == pytest.approx(hyp[heard_text.index("other") + 2][0])
    assert all(b["t"] >= a["t"] for a, b in zip(words, words[1:]))


def test_align_uses_synced_lyrics_shifted_to_this_file():
    lines = [{"text": f"line {k} words", "t": 10.0 + 4 * k} for k in range(8)]
    ref = prep.lines_to_words(lines)
    # this edit starts 7 s later; only some lines were heard
    hyp = []
    for k in (0, 2, 3, 5, 7):
        for j, w in enumerate(f"line {k} words".split()):
            hyp.append((17.0 + 4 * k + j * 0.3, 17.2 + 4 * k + j * 0.3, w))
    words = prep.align(ref, hyp, lines)["words"]
    first = {w["line"]: w["t"] for w in reversed(words)}
    assert first[4] == pytest.approx(17.0 + 16, abs=0.05)  # unheard line placed by the shifted lyric time


def test_onset_moves_early_starts_back():
    assert prep.onset(10.0, 11.0, "love") == pytest.approx(11.0 - 0.28)
    assert prep.onset(10.0, 10.2, "a") == 10.0


# ------------------------------------------------------------------ library
class FakeEngine:
    def transcribe(self, audio, prompt):
        words = "lay awake at night wondering how could i".split()
        return [(2.0 + i * 0.5, 2.4 + i * 0.5, " " + w, 0.9) for i, w in enumerate(words)]


def write_wav(path, audio):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(R)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())


def test_library_prepares_with_lyrics_and_without(tmp_path, tracks):
    src = tmp_path / "in"
    src.mkdir()
    write_wav(src / "Some Artist - Night Song.wav", tracks["t0"])
    write_wav(src / "02 Other - Unknown.wav", tracks["t1"])
    lib = prep.Library(tmp_path / "lib", engine_loader=FakeEngine)
    lib.fetch["lrclib"] = lambda a, t, d: ({"source": "LRCLIB", "synced": False, "text": "Lay awake at night\nWondering how could I"}
                                           if t == "Night Song" else None)
    added = lib.add_folder(src)
    assert {(a["artist"], a["title"]) for a in added} == {("Some Artist", "Night Song"), ("Other", "Unknown")}
    for _ in range(100):
        if all(d["status"] == "ready" for d in lib.items.values()):
            break
        import time
        time.sleep(0.1)
    by = {d["title"]: d for d in lib.items.values()}
    assert by["Night Song"]["source"] == "LRCLIB" and by["Night Song"]["words"][0]["text"] == "Lay"
    assert by["Night Song"]["words"][1]["line"] == 0 and by["Night Song"]["words"][4]["line"] == 1
    assert by["Unknown"]["source"] == "transcribed" and len(by["Unknown"]["words"]) == 8
    assert sorted(lib.index.tracks) == sorted(by[t]["id"] for t in by)
    # corrections are lined up again with what was heard
    tid = by["Unknown"]["id"]
    lib.edit(tid, text="Lay awake at night\nwondering how could I")
    w = lib.get(tid)["words"]
    assert [x["line"] for x in w] == [0, 0, 0, 0, 1, 1, 1, 1] and w[4]["t"] > w[3]["t"]
    # reloaded from disk
    lib2 = prep.Library(tmp_path / "lib")
    assert lib2.get(tid)["edited"] and len(lib2.index.tracks) == 2
    lib2.remove(tid)
    assert lib2.get(tid) is None and len(lib2.index.tracks) == 1


def test_musixmatch_needs_a_key():
    assert prep.musixmatch("a", "b", "") is None


def test_track_routes_need_the_header(tmp_path, tracks):
    from aiohttp import FormData
    from aiohttp.test_utils import TestClient, TestServer

    from lyricviz.hub import Hub
    from lyricviz.server import build_app

    async def go():
        hub = Hub()
        hub.library = prep.Library(tmp_path / "lib", engine_loader=FakeEngine)
        hub.library.fetch["lrclib"] = lambda *a: None
        client = TestClient(TestServer(build_app(hub)))
        await client.start_server()
        try:
            wav = tmp_path / "x.wav"
            write_wav(wav, tracks["t2"][:R * 8])
            fd = FormData()
            fd.add_field("file", wav.read_bytes(), filename="DJ - Track.wav")
            r = await client.post("/api/tracks", data=fd)
            assert r.status == 403
            fd = FormData()
            fd.add_field("file", wav.read_bytes(), filename="DJ - Track.wav")
            r = await client.post("/api/tracks", data=fd, headers={"X-Lyricviz": "1"})
            assert r.status == 200
            tid = (await r.json())["added"][0]["id"]
            for _ in range(100):  # let it finish preparing before the folder is cleaned up
                if hub.library.get(tid)["status"] in ("ready", "error"):
                    break
                await asyncio.sleep(0.05)
            assert hub.library.get(tid)["status"] == "ready"
            fd = FormData()
            fd.add_field("file", b"not audio", filename="../../evil.sh")
            r = await client.post("/api/tracks", data=fd, headers={"X-Lyricviz": "1"})
            assert r.status == 400
            r = await client.get("/api/tracks")
            assert [t["id"] for t in (await r.json())["tracks"]] == [tid]
            r = await client.post("/api/tracks/settings", data=json.dumps({"musixmatch_key": "SECRET-KEY-123"}), headers={"X-Lyricviz": "1"})
            assert (await r.json())["musixmatch"] is True
            r = await client.get("/api/tracks")
            listing = await r.json()
            assert "SECRET-KEY-123" not in json.dumps(listing)  # the key itself is never sent back
            assert listing["tracks"][0]["title"] == "Track" and listing["tracks"][0]["artist"] == "DJ"
            r = await client.delete(f"/api/tracks/{tid}", headers={"X-Lyricviz": "1"})
            assert r.status == 200 and hub.library.get(tid) is None
        finally:
            await client.close()

    asyncio.run(go())
