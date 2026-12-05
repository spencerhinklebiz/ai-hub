"""Prepare tracks: before the set, turn each of the DJ's tracks into timed words and a fingerprint.

For each track:
  1. Read the artist and title (file tags, else the file name).
  2. Fingerprint it, so it can be recognised live (match.py).
  3. Look up its lyrics (LRCLIB, free; Musixmatch if you have a licence key).
  4. Transcribe it on this computer (Whisper, with word times).
  5. Line the lyrics up with the transcription, so every word gets its time in THIS file (DJ edits and extended
     mixes differ from the release the lyrics were timed to). Without lyrics, the transcription is used as is.
The result is saved in the Tracks folder and can be reviewed and corrected in the control page.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import logging
import re
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

from .match import Index

log = logging.getLogger("lyricviz")

AUDIO_EXT = {".mp3", ".wav", ".aif", ".aiff", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".alac", ".mp4"}
UA = "LyricVisualizer (https://github.com)"


def default_dir() -> Path:
    return Path.home() / "Documents" / "Lyric Visualizer" / "Tracks"


# ---------------------------------------------------------------------------- words
def norm(t: str) -> str:
    return re.sub(r"[^a-z0-9']", "", t.lower()).replace("'", "")


LRC_LINE = re.compile(r"^((?:\[\d+:\d+(?:[.:]\d+)?\])+)(.*)$")
LRC_TIME = re.compile(r"\[(\d+):(\d+)(?:[.:](\d+))?\]")


def parse_lyrics(text: str) -> list[dict]:
    """Plain or LRC lyrics -> lines [{text, t (or None)}]. Section labels like [Chorus] are dropped."""
    out = []
    for raw in (text or "").splitlines():
        s = raw.strip()
        if not s:
            continue
        m = LRC_LINE.match(s)
        if m:
            body = m.group(2).strip()
            for mm, ss, ff in LRC_TIME.findall(m.group(1)):
                t = int(mm) * 60 + int(ss) + (int(ff) / (10 ** len(ff)) if ff else 0)
                if body:
                    out.append({"text": body, "t": t})
            continue
        if re.fullmatch(r"[\[(].*[\])]", s) or re.match(r"^\[\w+:", s):  # [Chorus], (x2), [ar:Artist]
            continue
        out.append({"text": s, "t": None})
    if out and all(l["t"] is not None for l in out):
        out.sort(key=lambda l: l["t"])
    return out


def lines_to_words(lines: list[dict]) -> list[dict]:
    words = []
    for i, l in enumerate(lines):
        for w in l["text"].split():
            words.append({"text": w, "line": i})
    return words


def onset(start: float, end: float, text: str) -> float:
    """Whisper's word start times on music run ~0.6 s early (a word's start swallows the gap before it); its end
    times are much closer. So the start is estimated back from the end. Measured on songs with known timings:
    83% of lines within 0.3 s, against 17% using the raw start."""
    dur = min(0.6, max(0.2, 0.07 * len(text)))
    return max(start, end - dur)


def heard_words(raw, early_starts=True) -> list[tuple[float, float, str]]:
    """Engine output (start, end, text, prob) -> cleaned (onset, end, text). Whisper's starts are moved back
    (see onset); Parakeet's are already right (median +0.03 s on the test songs)."""
    from .hear import tidy
    out = []
    for s, e, t, _p in raw:
        t = tidy(t)
        if t:
            out.append((round(onset(s, e, t) if early_starts else s, 3), round(e, 3), t))
    return out


def _sim(x: str, y: str) -> float:
    if not x or not y:
        return -1.0
    if x == y:
        return 2.0
    if len(x) > 2 and len(y) > 2 and (x.startswith(y[:3]) or difflib.SequenceMatcher(None, x, y).ratio() >= 0.7):
        return 1.0
    return -1.0


def pair_words(a: list[str], b: list[str]) -> list[tuple[int, int]]:
    """Global alignment of lyric words (a) to heard words (b), in order (Needleman-Wunsch). Repeated choruses
    stay paired with the right repeat because the whole song is aligned at once. Skipping heard words costs
    little (the transcription has extra and invented words); skipping lyric words costs a bit more."""
    n, m = len(a), len(b)
    if not n or not m:
        return []
    GAP_A, GAP_B = -0.6, -0.3  # skip a lyric word / skip a heard word
    S = np.array([[_sim(x, y) for y in b] for x in a], dtype=np.float32)
    H = np.zeros((n + 1, m + 1), dtype=np.float32)
    H[1:, 0] = GAP_A * np.arange(1, n + 1)
    H[0, 1:] = 0.0  # heard words before the first lyric are free (intro chatter, ad-libs)
    P = np.zeros((n + 1, m + 1), dtype=np.int8)  # 0 diag, 1 up (skip lyric), 2 left (skip heard)
    P[1:, 0] = 1
    P[0, 1:] = 2
    for i in range(1, n + 1):
        diag = H[i - 1, :-1] + S[i - 1]
        up = H[i - 1, 1:] + GAP_A
        row = np.empty(m + 1, dtype=np.float32)
        row[0] = H[i, 0]
        best = np.where(diag >= up, diag, up)
        ptr = np.where(diag >= up, 0, 1).astype(np.int8)
        # left moves depend on the row itself: sweep
        for j in range(1, m + 1):
            left = row[j - 1] + GAP_B
            if left > best[j - 1]:
                row[j] = left
                P[i, j] = 2
            else:
                row[j] = best[j - 1]
                P[i, j] = ptr[j - 1]
        H[i] = row
    # heard words after the last lyric are free too: end at the best cell of the last row
    j = int(np.argmax(H[n]))
    i = n
    pairs = []
    while i > 0 and j > 0:
        p = P[i, j]
        if p == 0:
            if S[i - 1, j - 1] > 0:
                pairs.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif p == 1:
            i -= 1
        else:
            j -= 1
    return pairs[::-1]


def align(ref: list[dict], hyp: list[tuple[float, float, str]], lines: list[dict] | None = None) -> dict:
    """Give each reference word a time from the transcription (hyp: (start, end, text)).
    Matched words take the heard time; the rest are placed between their matched neighbours (or by the lyrics'
    own line times, shifted to this file, when those are known). Returns {"words": [...], "matched": fraction}."""
    a = [norm(w["text"]) for w in ref]
    b = [norm(t) for _, _, t in hyp]
    times: list[float | None] = [None] * len(ref)
    ends: list[float | None] = [None] * len(ref)
    for i, j in pair_words(a, b):
        times[i], ends[i] = hyp[j][0], hyp[j][1]
    matched = sum(t is not None for t in times) / max(1, len(ref))

    # the lyrics' own line times (from another release) shifted onto this file. The shift is worked out per
    # section from the nearest lines that were heard, since DJ edits cut or repeat parts.
    anchors = []  # (line, shift)
    if lines and all(l.get("t") is not None for l in lines):
        for i, w in enumerate(ref):
            if times[i] is not None and (i == 0 or ref[i - 1]["line"] != w["line"]):
                anchors.append((w["line"], times[i] - lines[w["line"]]["t"]))

    def shift_for(line: int):
        if len(anchors) < 3:
            return None
        near = sorted(anchors, key=lambda a: abs(a[0] - line))[:5]
        d = np.array([x for _, x in near])
        med = float(np.median(d))
        return med if np.median(np.abs(d - med)) < 0.5 else None

    # fill the gaps
    idx = [i for i, t in enumerate(times) if t is not None]
    for i in range(len(ref)):
        if times[i] is not None:
            continue
        lt = lines[ref[i]["line"]].get("t") if lines else None
        shift = shift_for(ref[i]["line"]) if lt is not None else None
        if shift is not None:
            n_line = [k for k, w in enumerate(ref) if w["line"] == ref[i]["line"]]
            times[i] = lt + shift + 0.3 * n_line.index(i)
            continue
        prev = max((k for k in idx if k < i), default=None)
        nxt = min((k for k in idx if k > i), default=None)
        if prev is not None and nxt is not None:
            times[i] = times[prev] + (times[nxt] - times[prev]) * (i - prev) / (nxt - prev)
        elif prev is not None:
            times[i] = times[prev] + 0.35 * (i - prev)
        elif nxt is not None:
            times[i] = max(0.0, times[nxt] - 0.35 * (nxt - i))
        else:
            times[i] = 0.35 * i
    # keep them in order
    for i in range(1, len(times)):
        if times[i] < times[i - 1]:
            times[i] = times[i - 1] + 0.05
    out = []
    for i, w in enumerate(ref):
        nxt = times[i + 1] if i + 1 < len(ref) else times[i] + 0.6
        e = ends[i] if ends[i] is not None else min(times[i] + 0.4, nxt)
        out.append({"t": round(times[i], 3), "e": round(max(e, times[i] + 0.1), 3), "text": w["text"], "line": w["line"]})
    return {"words": out, "matched": round(matched, 3)}


def words_from_transcript(hyp: list[tuple[float, float, str]]) -> list[dict]:
    """No lyrics found: the transcription itself, broken into lines at pauses."""
    out, line, prev_end, n = [], 0, None, 0
    for s, e, t in hyp:
        if prev_end is not None and (s - prev_end > 0.7 or n >= 8):
            line += 1
            n = 0
        out.append({"t": round(s, 3), "e": round(e, 3), "text": t, "line": line})
        prev_end, n = e, n + 1
    return out


def text_of(words: list[dict]) -> str:
    lines: dict[int, list[str]] = {}
    for w in words:
        lines.setdefault(w["line"], []).append(w["text"])
    return "\n".join(" ".join(v) for _, v in sorted(lines.items()))


# ---------------------------------------------------------------------------- lyrics sources
def _get_json(url: str, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def lrclib(artist: str, title: str, duration: float | None) -> dict | None:
    q = {"artist_name": artist, "track_name": title}
    if duration:
        q["duration"] = int(round(duration))
    try:
        if artist and title:
            try:
                r = _get_json("https://lrclib.net/api/get?" + urllib.parse.urlencode(q))
                if r and (r.get("syncedLyrics") or r.get("plainLyrics")):
                    return {"source": "LRCLIB", "synced": bool(r.get("syncedLyrics")),
                            "text": r.get("syncedLyrics") or r.get("plainLyrics")}
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
        res = _get_json("https://lrclib.net/api/search?" + urllib.parse.urlencode({"q": f"{artist} {title}".strip()}))
        res = [x for x in res or [] if x.get("syncedLyrics") or x.get("plainLyrics")]
        if duration:
            res = [x for x in res if not x.get("duration") or abs(x["duration"] - duration) < 90] or res
        res.sort(key=lambda x: (not x.get("syncedLyrics"),))
        if res:
            x = res[0]
            return {"source": "LRCLIB", "synced": bool(x.get("syncedLyrics")), "text": x.get("syncedLyrics") or x.get("plainLyrics")}
    except Exception as e:
        log.info("LRCLIB lookup failed for %s - %s: %s", artist, title, e)
    return None


def musixmatch(artist: str, title: str, key: str) -> dict | None:
    """Musixmatch needs a licence key (developer.musixmatch.com). Free keys return only part of each song."""
    if not key:
        return None
    base = "https://api.musixmatch.com/ws/1.1/"
    q = {"q_artist": artist, "q_track": title, "apikey": key}
    try:
        sub = _get_json(base + "matcher.subtitle.get?" + urllib.parse.urlencode({**q, "subtitle_format": "lrc"}))
        body = (((sub.get("message") or {}).get("body") or {}).get("subtitle") or {}).get("subtitle_body")
        if body:
            return {"source": "Musixmatch", "synced": True, "text": body}
        ly = _get_json(base + "matcher.lyrics.get?" + urllib.parse.urlencode(q))
        body = (((ly.get("message") or {}).get("body") or {}).get("lyrics") or {}).get("lyrics_body")
        if body:
            body = re.split(r"\n\*{3,}.*", body)[0]  # drop the "not for commercial use" footer
            return {"source": "Musixmatch", "synced": False, "text": body}
    except Exception as e:
        log.info("Musixmatch lookup failed for %s - %s: %s", artist, title, e.__class__.__name__)
    return None


# ---------------------------------------------------------------------------- files
def file_id(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        h.update(f.read(1 << 20))
    h.update(str(path.stat().st_size).encode())
    return h.hexdigest()[:12]


def tags(path: Path) -> tuple[str, str]:
    artist = title = ""
    try:
        import mutagen
        m = mutagen.File(str(path), easy=True)
        if m and m.tags:
            artist = (m.tags.get("artist") or [""])[0]
            title = (m.tags.get("title") or [""])[0]
    except Exception:
        pass
    if not title:
        stem = re.sub(r"^\d+[\s._-]+", "", path.stem).replace("_", " ")
        parts = re.split(r"\s+-\s+|\s+–\s+", stem, maxsplit=1)
        if len(parts) == 2:
            artist, title = artist or parts[0].strip(), parts[1].strip()
        else:
            title = stem.strip()
    return artist.strip(), title.strip()


# ---------------------------------------------------------------------------- the library
class Library:
    """The prepared tracks: Tracks/audio/* (copies), Tracks/<id>.json (words), Tracks/index.npz (fingerprints)."""

    def __init__(self, folder: Path | None = None, engine_loader=None, settings=None, on_change=None):
        self.dir = Path(folder or default_dir())
        (self.dir / "audio").mkdir(parents=True, exist_ok=True)
        self.index = Index.load(self.dir / "index.npz")
        self.engine_loader = engine_loader  # () -> speech engine with transcribe(audio, prompt)
        self.settings_path = self.dir / "settings.json"
        self.settings = {"musixmatch_key": "", "lrclib": True}
        if self.settings_path.exists():
            try:
                self.settings.update(json.loads(self.settings_path.read_text()))
            except ValueError:
                pass
        if settings:
            self.settings.update(settings)
        self.on_change = on_change or (lambda item: None)
        self.items: dict[str, dict] = {}
        for p in sorted(self.dir.glob("*.json")):
            if p.name == "settings.json":
                continue
            try:
                d = json.loads(p.read_text())
                self.items[d["id"]] = d
            except (ValueError, KeyError):
                continue
        self._queue: list[str] = []
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._worker: threading.Thread | None = None
        self._engine = None
        self.fetch = {"lrclib": lrclib, "musixmatch": musixmatch}

    # -- what the page sees
    def summary(self, d: dict) -> dict:
        return {k: d.get(k) for k in ("id", "file", "artist", "title", "duration", "status", "step", "source", "synced",
                                      "matched", "error", "edited")} | {"words": len(d.get("words") or [])}

    def list(self) -> list[dict]:
        return [self.summary(d) for d in sorted(self.items.values(), key=lambda d: d.get("added", 0))]

    def get(self, tid: str) -> dict | None:
        return self.items.get(tid)

    def save_settings(self, **kw):
        self.settings.update({k: v for k, v in kw.items() if k in ("musixmatch_key", "lrclib")})
        self.settings_path.write_text(json.dumps(self.settings))
        try:
            self.settings_path.chmod(0o600)
        except OSError:
            pass

    # -- adding
    def add_file(self, src: Path, name: str | None = None, data: bytes | None = None) -> dict:
        """Copy (or write) a track into the library and queue it."""
        name = Path(name or src.name).name
        if Path(name).suffix.lower() not in AUDIO_EXT:
            raise ValueError(f"{name}: not an audio file")
        dest = self.dir / "audio" / name
        if data is not None:
            dest.write_bytes(data)
        elif Path(src).resolve() != dest.resolve():
            dest.write_bytes(Path(src).read_bytes())
        tid = file_id(dest)
        if tid in self.items and self.items[tid].get("status") == "ready":
            return self.summary(self.items[tid])
        artist, title = tags(dest)
        d = {"id": tid, "file": name, "artist": artist, "title": title, "status": "queued", "step": "waiting",
             "added": time.time(), "words": []}
        self.items[tid] = d
        self._save(d)
        self.queue(tid)
        return self.summary(d)

    def add_folder(self, folder: Path) -> list[dict]:
        out = []
        for p in sorted(Path(folder).rglob("*")):
            if p.suffix.lower() in AUDIO_EXT and not p.name.startswith("."):
                try:
                    out.append(self.add_file(p))
                except Exception as e:
                    log.warning("skipped %s: %s", p, e)
        return out

    def queue(self, tid: str):
        with self._lock:
            if tid not in self._queue:
                self._queue.append(tid)
        self._wake.set()
        if not self._worker or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._work, name="lyricviz-prep", daemon=True)
            self._worker.start()

    def remove(self, tid: str):
        d = self.items.pop(tid, None)
        if not d:
            return
        self.index.remove(tid)
        self.index.save(self.dir / "index.npz")
        (self.dir / f"{tid}.json").unlink(missing_ok=True)
        f = self.dir / "audio" / d["file"]
        if f.exists() and not any(x["file"] == d["file"] for x in self.items.values()):
            f.unlink()

    def edit(self, tid: str, text: str = None, artist: str = None, title: str = None, relookup=False) -> dict:
        """Corrected words (one line per line) are lined up again with the stored transcription."""
        d = self.items[tid]
        if artist is not None:
            d["artist"] = artist.strip()
        if title is not None:
            d["title"] = title.strip()
        if relookup:
            self.queue(tid)
            d["status"], d["step"] = "queued", "waiting"
        elif text is not None:
            lines = [{"text": l.strip(), "t": None} for l in text.splitlines() if l.strip()]
            hyp = [tuple(x) for x in d.get("heard") or []]
            d["words"] = align(lines_to_words(lines), hyp)["words"] if hyp else d["words"]
            d["edited"] = True
            d["source"] = (d.get("source") or "transcribed").replace(" (edited)", "") + " (edited)"
        self._save(d)
        self.on_change(self.summary(d))
        return self.summary(d)

    # -- the work
    def _save(self, d: dict):
        p = self.dir / f"{d['id']}.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False))
        tmp.replace(p)

    def _set(self, d, **kw):
        d.update(kw)
        self._save(d)
        self.on_change(self.summary(d))

    def _work(self):
        while True:
            with self._lock:
                tid = self._queue.pop(0) if self._queue else None
            if tid is None:
                self._wake.clear()
                if not self._wake.wait(30):
                    self._engine = None  # free the memory (the prep model is the big one) until next time
                    return
                continue
            d = self.items.get(tid)
            if d:
                try:
                    self.prepare(d)
                except Exception as e:
                    log.exception("couldn't prepare %s", d.get("file"))
                    self._set(d, status="error", step="", error=str(e))

    def prepare(self, d: dict):
        from .hear import RATE, read_file
        path = self.dir / "audio" / d["file"]
        self._set(d, status="working", step="reading the audio", error="")
        audio = read_file(str(path))
        d["duration"] = round(len(audio) / RATE, 1)
        self._set(d, step="fingerprinting")
        self.index.add(d["id"], audio)
        self.index.save(self.dir / "index.npz")

        lyr = None
        if not d.get("edited"):
            self._set(d, step="looking up lyrics")
            if self.settings.get("musixmatch_key"):
                lyr = self.fetch["musixmatch"](d["artist"], d["title"], self.settings["musixmatch_key"])
            if not lyr and self.settings.get("lrclib", True):
                lyr = self.fetch["lrclib"](d["artist"], d["title"], d["duration"])

        self._set(d, step="listening to the vocals (transcribing)")
        if self._engine is None and self.engine_loader:
            self._set(d, step="loading the speech model (the first time downloads it)")
            self._engine = self.engine_loader()
            self._set(d, step="listening to the vocals (transcribing)")
        engine = self._engine
        hyp = []
        if engine:
            hyp = heard_words(engine.transcribe(audio, "Song lyrics."), getattr(engine, "early_starts", True))
        d["heard"] = hyp

        if d.get("edited"):
            ref = lines_to_words([{"text": l, "t": None} for l in text_of(d["words"]).splitlines()])
            res = align(ref, hyp)
            d["words"] = res["words"]
        elif lyr:
            lines = parse_lyrics(lyr["text"])
            res = align(lines_to_words(lines), hyp, lines)
            d.update(words=res["words"], source=lyr["source"], synced=lyr["synced"], matched=res["matched"])
        else:
            d.update(words=words_from_transcript(hyp), source="transcribed", synced=False, matched=None)
        self._set(d, status="ready", step="")
        log.info("Prepared %s - %s: %d words (%s)", d["artist"], d["title"], len(d["words"]), d.get("source"))
