"""Hear: transcribe the singing in live audio, word by word, on this computer (no internet, no lyric lookup).

How it works
  * Audio comes from an input device (microphone, or a line from the mixer) at 16 kHz mono.
  * Every `step` seconds the last few seconds of audio are run through a speech recognition model that runs
    locally. The default is NVIDIA's Parakeet TDT 0.6B (via onnx-asr): on test songs it got ~75% of the sung
    words right with a median delay of ~1.1 s after each word ends, where Whisper small got 50-65% at 2-3 s.
    Whisper (faster-whisper on any computer; mlx-whisper on the GPU of Apple Silicon Macs) is the fallback.
  * A word is shown once two passes in a row agree on it ("local agreement"). That keeps guesses that would
    flicker or change off the screen, at the cost of about one step of extra delay.
  * Whisper is known to invent text over music ("Thank you for watching", "♪"). Quiet audio is skipped, passes
    the model itself rates as probably not speech are dropped, and the usual invented phrases are filtered out.
"""
from __future__ import annotations

import logging
import platform
import re
import threading
import time
from dataclasses import dataclass

import numpy as np

log = logging.getLogger("lyricviz")

RATE = 16000


@dataclass
class Word:
    start: float  # seconds, on the listener's clock
    end: float
    text: str


# ---------------------------------------------------------------------------- engines
MODELS = {  # size -> (faster-whisper name, mlx-whisper repo)
    "tiny": ("tiny.en", "mlx-community/whisper-tiny.en-mlx"),
    "base": ("base.en", "mlx-community/whisper-base.en-mlx"),
    "small": ("small.en", "mlx-community/whisper-small.en-mlx"),
    "medium": ("medium.en", "mlx-community/whisper-medium.en-mlx"),
    "turbo": ("large-v3-turbo", "mlx-community/whisper-large-v3-turbo"),
}
MULTI = {"tiny": "tiny", "base": "base", "small": "small", "medium": "medium", "turbo": "large-v3-turbo"}
PROMPT = "Song lyrics."


def apple_silicon() -> bool:
    return platform.system() == "Darwin" and platform.machine() == "arm64"


class Parakeet:
    """NVIDIA Parakeet TDT 0.6B (onnx-asr). More accurate than Whisper on singing in our tests, no invented
    "thank you for watching" text over instrumentals, and its word times aren't early (Whisper's are)."""
    name = "Parakeet (CPU)"
    early_starts = False
    PIECE = 20 * RATE  # it's made for short pieces; prepare long files 20 s at a time

    def __init__(self, size="auto", language="en", threads=0):
        import onnx_asr
        model = "nemo-parakeet-tdt-0.6b-v2" if language == "en" else "nemo-parakeet-tdt-0.6b-v3"  # v3: 25 languages
        kw = {}
        if threads:
            import onnxruntime
            so = onnxruntime.SessionOptions()
            so.intra_op_num_threads = threads
            kw["sess_options"] = so
        self.model = onnx_asr.load_model(model, **kw).with_timestamps()
        self.transcribe(np.zeros(RATE, dtype=np.float32), "")  # load it now, not on the first song

    def _piece(self, audio):
        r = self.model.recognize(audio)
        toks = list(zip(r.tokens or [], r.timestamps or []))
        words = []  # [start, end, text]
        for i, (tok, ts) in enumerate(toks):
            if tok.startswith(" ") or not words:
                words.append([float(ts), float(ts) + 0.08, tok.strip()])
            else:
                words[-1][2] += tok
            nxt = float(toks[i + 1][1]) if i + 1 < len(toks) else float(ts) + 0.24
            words[-1][1] = min(nxt, float(ts) + 0.6)
        return [(a, b, " " + t, 1.0) for a, b, t in words if t]

    def transcribe(self, audio: np.ndarray, prompt: str) -> list[tuple[float, float, str, float]]:
        out = []
        for i in range(0, max(len(audio), 1), self.PIECE):
            piece = audio[i:i + self.PIECE]
            if len(piece) < RATE // 4:
                break
            off = i / RATE
            out += [(a + off, b + off, t, p) for a, b, t, p in self._piece(piece)]
        return out


class FasterWhisper:
    name = "faster-whisper (CPU)"
    early_starts = True  # word start times run ~0.6 s early on music

    def __init__(self, size="base", language="en", threads=0):
        from faster_whisper import WhisperModel
        model = MODELS[size][0] if language == "en" else MULTI[size]
        self.language = language
        self.model = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=threads)

    def transcribe(self, audio: np.ndarray, prompt: str) -> list[tuple[float, float, str, float]]:
        segs, _ = self.model.transcribe(
            audio, language=self.language, beam_size=1, word_timestamps=True, initial_prompt=prompt,
            condition_on_previous_text=False, vad_filter=False, temperature=0.0, max_new_tokens=110)
        out = []
        for s in segs:
            if (s.no_speech_prob > 0.6 and s.avg_logprob < -0.7) or s.compression_ratio > 2.4 or junk(s.text):
                continue
            for w in s.words or []:
                out.append((w.start, w.end, w.word, w.probability))
        return out


class MLXWhisper:
    name = "mlx-whisper (Apple GPU)"
    early_starts = True

    def __init__(self, size="base", language="en", threads=0):
        import mlx_whisper
        self.mlx = mlx_whisper
        self.language = language
        if language == "en" or size == "turbo":
            self.repo = MODELS[size][1]
        else:
            self.repo = f"mlx-community/whisper-{MULTI[size]}-mlx"
        self.transcribe(np.zeros(RATE, dtype=np.float32), "")  # load the model now, not on the first song

    def transcribe(self, audio, prompt):
        r = self.mlx.transcribe(audio, path_or_hf_repo=self.repo, language=self.language, word_timestamps=True,
                                initial_prompt=prompt, condition_on_previous_text=False, temperature=0.0, verbose=None)
        out = []
        for s in r.get("segments", []):
            if ((s.get("no_speech_prob", 0) > 0.6 and s.get("avg_logprob", 0) < -0.7) or s.get("compression_ratio", 0) > 2.4
                    or junk(s.get("text", ""))):
                continue
            for w in s.get("words", []):
                out.append((w["start"], w["end"], w["word"], w.get("probability", 1.0)))
        return out


def has_parakeet() -> bool:
    try:
        import onnx_asr  # noqa: F401
        return True
    except ImportError:
        return False


def load_engine(engine="auto", size="base", language="en", threads=0):
    """engine: auto (Parakeet if installed, else Whisper), parakeet, whisper (best Whisper here), mlx, faster."""
    if engine == "parakeet" or (engine == "auto" and has_parakeet()):
        try:
            return Parakeet(size, language, threads)
        except Exception:
            if engine == "parakeet":
                raise
            log.exception("Parakeet didn't load; using Whisper instead")
    if engine in ("auto", "whisper", "mlx") and apple_silicon():
        try:
            return MLXWhisper(size, language, threads)
        except ImportError:
            if engine == "mlx":
                raise
    return FasterWhisper(size, language, threads)


# ---------------------------------------------------------------------------- cleaning
JUNK = [re.compile(p, re.I) for p in (
    r"thanks? (you )?for watching", r"subscribe", r"like and subscribe", r"see you (in the )?next", r"subtitles? by",
    r"transcri(bed|ption) by", r"^\W*(music|instrumental|applause|laughs?|laughter|singing|inaudible|music playing)\W*$", r"amara\.org", r"^song lyrics\.?$", r"copyright", r"www\.", r"\.com\b")]
WORDISH = re.compile(r"[\w']", re.U)


def norm(t: str) -> str:
    return re.sub(r"[^\w']", "", t.lower())


NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()


def tidy(text: str) -> str:
    t = text.strip().strip("♪♫*#").strip()
    t = re.sub(r"^[\"(\[]+|[\")\]]+$", "", t)
    t = t.rstrip(".,;:")  # sentence punctuation looks odd on a big word; keep ! ? and apostrophes
    if t.isdigit() and int(t) <= 20:  # sung counting reads better spelled out ("one two three")
        t = NUMBERS[int(t)]
    return t


def junk(text: str) -> bool:
    return any(p.search(text) for p in JUNK)


def no_loops(words: list[Word], most=4) -> list[Word]:
    """Cut a pass where the model gets stuck repeating itself (the same 1-3 words over and over)."""
    keys = [norm(w.text) for w in words]
    for i in range(len(keys)):
        for n in (1, 2, 3):
            run = keys[i:i + n]
            if len(run) < n:
                continue
            reps = 1
            while keys[i + reps * n:i + (reps + 1) * n] == run:
                reps += 1
            if reps > most:
                return words[:i + n * most]
    return words


# ---------------------------------------------------------------------------- streaming
class Streamer:
    """Feed audio in, get confirmed words out. Not thread-safe: one thread calls insert/process."""

    def __init__(self, engine, step=1.0, window=10.0, min_level=0.004, fast=True, margin=0.4):
        self.engine = engine
        self.fast = fast  # also show words the first time they're heard, once they're `margin` s from the live edge
        self.margin = margin
        self.step = step
        self.window = window
        self.min_level = min_level
        self.audio = np.zeros(0, dtype=np.float32)
        self.offset = 0.0  # time of audio[0]
        self.committed: list[Word] = []
        self.pending: list[Word] = []  # last pass's words after the committed ones
        self.last_end = 0.0
        self.quiet = True
        self.busy_s = 0.0  # time the last pass took

    @property
    def now(self) -> float:
        return self.offset + len(self.audio) / RATE

    def insert(self, chunk: np.ndarray):
        self.audio = np.concatenate([self.audio, chunk.astype(np.float32)])

    def prompt(self) -> str:
        tail = " ".join(w.text for w in self.committed[-30:])
        return (PROMPT + " " + tail)[-220:]

    def process(self) -> list[Word]:
        if len(self.audio) < RATE * 0.5:
            return []
        recent = self.audio[-int(RATE * 3):]
        level = float(np.sqrt(np.mean(recent ** 2)))
        self.quiet = level < self.min_level
        if self.quiet:
            self.pending = []
            self._trim(self.now - 1.0)
            return []
        t0 = time.perf_counter()
        raw = self.engine.transcribe(self.audio, self.prompt())
        self.busy_s = time.perf_counter() - t0
        words = []
        for s, e, text, p in raw:
            text = tidy(text)
            if not text or p < 0.05:
                continue
            words.append(Word(self.offset + s, self.offset + e, text))
        words = no_loops([w for w in words if WORDISH.search(w.text)])
        # only what comes after what's already on screen
        words = [w for w in words if w.start >= self.last_end - 0.15]
        words = self._skip_repeat(words)
        new = []
        for a, b in zip(self.pending, words):
            if norm(a.text) != norm(b.text):
                break
            new.append(b)
        if self.fast:
            for w in words[len(new):]:
                if w.end > self.now - self.margin:
                    break
                new.append(w)
        self.pending = words[len(new):]
        if new:
            self.committed += new
            self.committed = self.committed[-200:]
            self.last_end = new[-1].end
        # keep the window short: cut at the last confirmed word, or keep the newest seconds when nothing confirms
        if self.now - self.offset > self.window:
            self._trim(self.last_end if self.last_end > self.offset + 1 else self.now - self.window / 2)
        return new

    def _skip_repeat(self, words: list[Word]) -> list[Word]:
        """The new pass often starts with the last confirmed words again; drop that overlap."""
        if not self.committed or not words:
            return words
        tail = [norm(w.text) for w in self.committed[-5:]]
        head = [norm(w.text) for w in words]
        for n in range(min(5, len(head), len(tail)), 0, -1):
            if tail[-n:] == head[:n]:
                return words[n:]
        return words

    def _trim(self, t: float):
        t = min(t, self.now)
        cut = int((t - self.offset) * RATE)
        if cut > 0:
            self.audio = self.audio[cut:]
            self.offset += cut / RATE
            self.pending = [w for w in self.pending if w.start >= self.offset]


# ---------------------------------------------------------------------------- audio sources
def list_inputs() -> list[dict]:
    import sounddevice as sd
    out = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            out.append({"index": i, "name": d["name"], "channels": d["max_input_channels"]})
    return out


def find_input(spec):
    """None -> default input; a number -> that device; text -> first input whose name contains it."""
    if spec in (None, "", "default"):
        return None
    if str(spec).isdigit():
        return int(spec)
    for d in list_inputs():
        if str(spec).lower() in d["name"].lower():
            return d["index"]
    raise ValueError(f"No audio input matches '{spec}'. Inputs: " + ", ".join(d["name"] for d in list_inputs()))


def read_file(path: str) -> np.ndarray:
    """Any audio file -> 16 kHz mono float32 (uses ffmpeg via faster-whisper's decoder, or PyAV)."""
    try:
        from faster_whisper.audio import decode_audio
        return decode_audio(path, sampling_rate=RATE)
    except Exception:
        import subprocess
        raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(RATE), "-"],
                             check=True, capture_output=True).stdout
        return np.frombuffer(raw, dtype=np.float32).copy()


# ---------------------------------------------------------------------------- the listener thread
class Listener:
    """Captures audio and calls on_words(list[Word]) from its own thread whenever words are confirmed.
    on_status(dict) reports level, state and timings for the control page."""

    def __init__(self, engine, device=None, file=None, step=1.0, gain=1.0, on_words=None, on_status=None, channel=None,
                 on_audio=None, keep=6.0, fast=None):
        self.engine = engine
        # on_audio(last_seconds, time_of_last_sample) -> True when a prepared track is being followed, in which case
        # live transcription is skipped (it isn't needed, and it's the heavy part)
        self.on_audio = on_audio
        self.keep = int(keep * RATE)
        self.recent = np.zeros(0, dtype=np.float32)
        self.last_t = 0.0
        self.device = device
        self.file = file
        self.step = step
        self.gain = gain
        self.channel = channel
        self.on_words = on_words or (lambda ws: None)
        self.on_status = on_status or (lambda s: None)
        # Parakeet waits for two passes to agree (75% right at ~1.1 s, against 66% at ~0.9 s showing first guesses)
        if fast is None:
            fast = getattr(engine, "early_starts", True)
        self.streamer = Streamer(engine, step=step, fast=fast, window=8.0 if not fast else 10.0)
        self._q: list[np.ndarray] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.thread: threading.Thread | None = None
        self.error = ""
        self.level = 0.0
        self.started = 0.0

    def start(self):
        self._stop.clear()
        self.started = time.monotonic()
        self.thread = threading.Thread(target=self._run, name="lyricviz-hear", daemon=True)
        self.thread.start()

    def stop(self):
        self._stop.set()
        if self.thread:
            self.thread.join(timeout=5)
        self.thread = None

    @property
    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def _push(self, data: np.ndarray):
        if data.ndim > 1:
            data = data[:, self.channel] if self.channel is not None else data.mean(axis=1)
        data = np.clip(data * self.gain, -1, 1).astype(np.float32)
        self.level = float(np.sqrt(np.mean(data ** 2))) if len(data) else 0.0
        with self._lock:
            self._q.append(data)
            self.last_t = time.monotonic()

    def _drain(self) -> float:
        with self._lock:
            q, self._q = self._q, []
            t = self.last_t
        for c in q:
            self.streamer.insert(c)
        if q:
            self.recent = np.concatenate([self.recent] + q)[-self.keep:]
        return t

    def _run(self):
        try:
            if self.file:
                self._run_file()
            else:
                self._run_device()
        except Exception as e:  # report to the page instead of dying silently
            self.error = str(e)
            log.exception("listening stopped")
            self.on_status({"state": "error", "error": self.error})

    def _loop(self):
        nxt = time.monotonic() + self.step
        while not self._stop.is_set():
            wait = nxt - time.monotonic()
            if wait > 0:
                self._stop.wait(wait)
            nxt = max(nxt + self.step, time.monotonic())
            t_last = self._drain()
            following = False
            if self.on_audio and len(self.recent) >= RATE * 3:
                try:
                    following = bool(self.on_audio(self.recent, t_last))
                except Exception:
                    log.exception("track matching failed")
            s = self.streamer
            if following:
                s.pending = []
                s._trim(s.now - 1.0)
                s.busy_s = 0.0
            else:
                words = s.process()
                if words:
                    self.on_words(words)
            self.on_status({"state": "quiet" if s.quiet else "listening", "level": round(self.level, 4),
                            "busy": round(s.busy_s, 2), "behind": round(s.busy_s - self.step, 2),
                            "pending": " ".join(w.text for w in s.pending)})

    def _run_device(self):
        import sounddevice as sd
        info = sd.query_devices(self.device, "input")
        log.info("Listening on '%s'", info["name"])
        self.on_status({"state": "listening", "device": info["name"]})
        ch = min(int(info["max_input_channels"]), 2) if self.channel is None else int(info["max_input_channels"])
        with sd.InputStream(device=self.device, channels=ch, samplerate=RATE, dtype="float32", blocksize=1600,
                            callback=lambda d, n, t, st: self._push(d.copy())):
            self._loop()

    def _run_file(self):
        """Play a file into the listener in real time (for testing without a microphone)."""
        audio = read_file(self.file)
        log.info("Listening to file %s (%.0f s)", self.file, len(audio) / RATE)
        self.on_status({"state": "listening", "device": f"file: {self.file}"})
        stop = self._stop

        def feeder():
            t0 = self.file_t0 = time.monotonic()
            i = 0
            blk = 1600
            while i < len(audio) and not stop.is_set():
                d = t0 + (i + blk) / RATE - time.monotonic()  # like a sound card: a block arrives once it's recorded
                if d > 0:
                    stop.wait(d)
                self._push(audio[i:i + blk])
                i += blk
        threading.Thread(target=feeder, daemon=True).start()
        self._loop()


# ---------------------------------------------------------------------------- offline check
def simulate(engine, audio: np.ndarray, step=1.0, fast=True) -> tuple[list[tuple[Word, float]], float]:
    """Run the streamer over a recording as if live. Returns (word, time it was confirmed) pairs and the
    real-time factor (processing time / audio time; under 1.0 keeps up)."""
    s = Streamer(engine, step=step, fast=fast)
    out = []
    busy = 0.0
    n = int(RATE * step)
    for i in range(0, len(audio), n):
        s.insert(audio[i:i + n])
        t0 = time.perf_counter()
        ws = s.process()
        dt = time.perf_counter() - t0
        busy += dt
        for w in ws:
            out.append((w, s.now + dt))  # confirmed when this pass finished
    return out, busy / (len(audio) / RATE)
