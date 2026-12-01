"""Record a set, to tune the assistant on real music.

A recording is a folder: recordings/<date_time>/
  audio.flac     what came in (mono, before auto gain)
  events.jsonl   one JSON object per line: what the analysis heard, a grid snapshot every bar,
                 and every correction you made (THIS IS THE ONE, nudges, DROP NOW, ...),
                 each with "t" = seconds into audio.flac
  summary.json   length, counts

`python -m ldvj replay <folder>` plays it back through the analysis and reports where the
assistant and you disagreed.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
RECORDINGS = ROOT / "recordings"


class Recorder:
    def __init__(self):
        self.folder: Path | None = None
        self._audio = None
        self._events = None
        self._t0: float | None = None       # monotonic time of the first recorded sample
        self.samples = 0
        self.sr = 0
        self.counts = {"analysis": 0, "you": 0, "bar": 0}
        self.lock = threading.Lock()

    @property
    def on(self) -> bool:
        return self.folder is not None

    def start(self, sr: int, folder: Path | None = None, audio: bool = True) -> Path:
        self.stop()
        folder = folder or RECORDINGS / time.strftime("%Y-%m-%d_%H%M%S")
        folder.mkdir(parents=True, exist_ok=True)
        with self.lock:
            self.folder, self.sr, self.samples, self._t0 = folder, sr, 0, None
            self.counts = {"analysis": 0, "you": 0, "bar": 0}
            self._events = (folder / "events.jsonl").open("a")
            if audio and sr:
                import soundfile as sf
                self._audio = sf.SoundFile(folder / "audio.flac", "w", samplerate=sr, channels=1, format="FLAC")
        return folder

    def t(self, mono_time: float) -> float | None:
        """Seconds into audio.flac for a monotonic time."""
        return None if self._t0 is None else round(mono_time - self._t0, 4)

    def audio(self, block: np.ndarray, t0: float) -> None:
        if not self.on:
            return
        with self.lock:
            if self._t0 is None:
                self._t0 = t0
            x = block.mean(axis=1) if block.ndim > 1 else block
            if self._audio is not None:
                self._audio.write(x.astype(np.float32))
            self.samples += len(x)

    def event(self, kind: str, data: dict, mono_time: float) -> None:
        if not self.on:
            return
        with self.lock:
            if self._events is None:
                return
            rec = {"t": self.t(mono_time), "kind": kind, **data}
            self._events.write(json.dumps(rec, default=_plain) + "\n")
            self.counts[kind] = self.counts.get(kind, 0) + 1

    def status(self) -> dict:
        if not self.on:
            return {"on": False}
        secs = self.samples / self.sr if self.sr else 0
        return {"on": True, "folder": str(self.folder), "seconds": round(secs), **self.counts}

    def stop(self) -> dict | None:
        with self.lock:
            if self.folder is None:
                return None
            summary = {"seconds": round(self.samples / self.sr, 1) if self.sr else 0, "sr": self.sr, **self.counts}
            if self._audio is not None:
                self._audio.close()
            if self._events is not None:
                self._events.close()
            (self.folder / "summary.json").write_text(json.dumps(summary, indent=2))
            self.folder, self._audio, self._events = None, None, None
            return summary


def _plain(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


# ------------------------------------------------------------------- replay
def replay(folder: str | Path, center_bpm: float = 128.0) -> dict:
    """Play a recording back through the live analysis (in simulated time) and line it up with
    what the person did during the set."""
    from .analysis import LiveAnalyzer
    from .clock import BeatClock
    from .timecoder import load_audio
    folder = Path(folder)
    audio_path = folder / "audio.flac" if folder.is_dir() else folder
    y, sr = load_audio(audio_path)
    you = []
    ev_path = (folder / "events.jsonl") if folder.is_dir() else None
    if ev_path and ev_path.exists():
        for line in ev_path.read_text().splitlines():
            r = json.loads(line)
            if r.get("kind") == "you" and r.get("t") is not None:
                you.append(r)
    clock = BeatClock(center_bpm, anchor=0.0)
    la = LiveAnalyzer(sr, clock, center_bpm)
    timeline, corrections = [], []
    you_i = 0
    block = 512
    for i in range(0, len(y), block):
        ts = i / sr
        for e in la.feed(y[i:i + block], ts):
            if e[0] in ("section", "drop", "song_start", "song_end", "song_change", "meter", "drop_cancel",
                        "phrase_lock", "anchored"):
                timeline.append({"t": round(ts, 2), "event": e[0], "detail": [x if isinstance(x, (int, str)) else
                                                                              round(float(x), 2) for x in e[1:]]})
        while you_i < len(you) and you[you_i]["t"] <= ts:
            r = you[you_i]
            you_i += 1
            pos = clock.position_at(ts)
            frac = clock.beat_at(ts) - round(clock.beat_at(ts))
            corrections.append({"t": r["t"], "you": r.get("cmd"), "args": {k: v for k, v in r.items()
                                                                          if k not in ("t", "kind", "cmd", "pos")},
                                "you_saw": r.get("pos"), "replay_pos": pos.label(),
                                "replay_beat_offset_ms": round(frac * clock.period * 1000),
                                "replay_section": la.structure.state.section, "replay_bpm": round(clock.bpm, 2)})
    return {"seconds": round(len(y) / sr, 1), "bpm_end": round(clock.bpm, 2), "timeline": timeline,
            "corrections": corrections,
            "summary": {k: sum(1 for c in corrections if c["you"] == k) for k in sorted({c["you"] for c in corrections})}}
