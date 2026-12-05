"""Ears: the bridge listens to the music itself and puts the sung words on every output (NDI, the plugin, the page).

Two ways, chosen automatically all the time:
  * Prepared tracks (prep.py): the track playing is recognised from its fingerprint and its prepared words are shown
    on the beat (a little early, `lead`, to make up for NDI and Resolume), following the DJ's speed changes.
  * Anything else: the singing is transcribed live (hear.py), about 1 s behind.

Runs entirely on this computer. The control page only switches it on and off and picks the input; the words go
to NDI even if no browser is open.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time

from .livewords import LiveCards

log = logging.getLogger("lyricviz")


class Ears:
    def __init__(self, hub, engine="auto", model="auto", device=None, file=None, step=None, language="en",
                 all_fonts=None, library=None, lead=0.12):
        self.hub = hub
        self.library = library
        self.lead = lead
        self.follower = None
        if library is not None:
            from .match import Follower
            self.follower = Follower(library.index)
        self._play = {"track": None, "wi": 0, "reset": True, "line": None}
        self.engine_name = engine
        self.model = model
        self.device = device
        self.file = file
        self.step = step
        self.language = language
        self.cards = LiveCards(all_fonts=all_fonts)
        self.engine = None
        self.listener = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.state = {"type": "hearing", "on": False, "state": "off", "engine": "", "model": "", "device": "",
                      "error": "", "level": 0, "busy": 0, "pending": "", "heard": "",
                      "track": "", "sync": "", "mode": "live"}
        self._loading = threading.Lock()
        self._task = None
        self._last_status = 0.0
        self.heard: list[str] = []

    # ------------------------------------------------------------ lifecycle
    async def begin(self, listen=False):
        self.loop = asyncio.get_running_loop()
        self._task = asyncio.create_task(self._ticker())
        self.hub.ears = self
        # Load the model in the background now, so the first song isn't kept waiting (first run downloads it).
        threading.Thread(target=self._load, daemon=True).start()
        if listen:  # don't wait here: the control page has to start while the model loads (minutes the first time)
            self.state["on"] = True
            asyncio.create_task(self.set_on(True))

    def _pick(self):
        from . import hear
        if self.engine_name == "parakeet" or (self.engine_name == "auto" and hear.has_parakeet()):
            return "parakeet", self.step or 0.5
        mlx = self.engine_name in ("mlx", "whisper", "auto") and hear.apple_silicon()
        model = self.model if self.model != "auto" else ("small" if mlx else "base")
        step = self.step or (0.5 if mlx else 1.0)
        return model, step

    def _load(self):
        with self._loading:
            if self.engine:
                return self.engine
            from . import hear
            model, _ = self._pick()
            self._status(state="loading", engine="", model=model)
            log.info("Loading speech recognition model '%s' (the first time downloads it)…", model)
            try:
                t = time.monotonic()
                self.engine = hear.load_engine(self.engine_name, model, self.language)
                log.info("Speech recognition ready: %s, model %s (%.1f s)", self.engine.name, model, time.monotonic() - t)
                self._status(state="ready" if not self.state["on"] else "starting", engine=self.engine.name, model=model,
                             error="")
            except Exception as e:
                log.exception("couldn't load speech recognition")
                self._status(state="error", error=f"Couldn't load speech recognition: {e}")
            return self.engine

    async def set_on(self, on: bool, device=None):
        if device is not None and device != self.device:
            self.device = device
            if self.listener:
                await self._stop()
        if on and not self.listener:
            self.state["on"] = True
            engine = await asyncio.to_thread(self._load)
            if not engine or not self.state["on"]:
                return
            from . import hear
            _, step = self._pick()
            try:
                dev = hear.find_input(self.device) if not self.file else None
            except Exception as e:
                self._status(state="error", error=str(e))
                return
            lst = hear.Listener(engine, device=dev, file=self.file, step=step,
                                on_words=lambda ws: self.listener is lst and self._words(ws),
                                on_status=lambda st: self.listener is lst and self._status(**st),
                                on_audio=lambda a, t: self.listener is lst and self._on_audio(a, t))
            self.listener = lst
            self.listener.start()
            log.info("Listening for lyrics (step %.1f s)", step)
        elif not on:
            self.state["on"] = False
            self._status(state="off", pending="")
            self._push_status(force=True)  # tell the page now; the last pass may still be finishing
            await self._stop()
        self._status()

    async def _stop(self):
        lst, self.listener = self.listener, None
        if lst:
            await asyncio.to_thread(lst.stop)
        self.cards.queue.clear()

    async def close(self):
        await self._stop()
        if self._task:
            self._task.cancel()

    def configure(self, msg: dict):
        if msg.get("mode") in ("auto", "phrase", "word", "line"):
            self.cards.mode = msg["mode"]
        if msg.get("maxWords"):
            self.cards.max_words = max(2, min(8, int(msg["maxWords"])))
        if msg.get("clean") in ("off", "mask", "skip"):
            self.cards.clean = msg["clean"]

    # ------------------------------------------------------------ prepared tracks (listener thread)
    def _on_audio(self, recent, t_last) -> bool:
        """Is a prepared track playing? Keeps the follower's clock up to date. True = skip live transcription."""
        f, lib = self.follower, self.library
        if not f or not lib or not lib.index.tracks:
            return False
        from .hear import RATE
        res = f.update(recent[-5 * RATE:], t_last)
        if res in ("new", "moved"):
            self._play["reset"] = True
        item = lib.get(f.track) if f.track else None
        if not item or item.get("status") != "ready":
            if self.state["mode"] != "live":
                self._status(mode="live", track="", sync="")
            return False
        name = " – ".join(x for x in (item.get("artist"), item.get("title")) if x) or item.get("file", "")
        pct = (f.rate - 1) * 100
        sync = "in sync" + (f" · {pct:+.0f}% speed" if abs(pct) >= 0.5 else "") + (" · checking…" if res == "holding" else "")
        self._status(mode="prepared", track=name, sync=sync, state="listening")
        return True

    def _due_words(self):
        """Words of the prepared track whose time has come (called by the ticker)."""
        f, lib = self.follower, self.library
        if not f or not f.track or not self.listener or self.state["mode"] != "prepared":
            return []
        item = lib.get(f.track) if lib else None
        words = (item or {}).get("words") or []
        pos = f.position()
        if pos is None or not words:
            return []
        pos += self.lead
        p = self._play
        if p["reset"] or p["track"] != f.track:
            p.update(track=f.track, reset=False, line=None,
                     wi=next((i for i, w in enumerate(words) if w["t"] >= pos), len(words)))
            return [("clear", None)]
        out = []
        while p["wi"] < len(words) and words[p["wi"]]["t"] <= pos:
            w = words[p["wi"]]
            if pos - w["t"] < 1.0:  # don't dump a backlog after a hiccup
                out += self.cards.show_now(w["text"], line_break=w["line"] != p["line"])
                self.heard = (self.heard + [w["text"]])[-40:]
                self.state["heard"] = " ".join(self.heard[-14:])
            p["line"] = w["line"]
            p["wi"] += 1
        return out

    # ------------------------------------------------------------ from the listener thread
    def _words(self, words):
        if self.state.get("mode") == "prepared":
            return
        if self.loop:
            self.loop.call_soon_threadsafe(self._add, words)

    def _add(self, words):
        self.cards.add(words)
        self.heard = (self.heard + [w.text for w in words])[-40:]
        self.state["heard"] = " ".join(self.heard[-14:])

    def _status(self, **kw):
        self.state.update({k: v for k, v in kw.items() if k in self.state and v is not None})
        if self.loop:
            self.loop.call_soon_threadsafe(self._push_status)

    def _push_status(self, force=False):
        t = time.monotonic()
        if not force and t - self._last_status < 0.25 and self.state["state"] in ("listening", "quiet"):
            return
        self._last_status = t
        asyncio.ensure_future(self.hub.broadcast(dict(self.state), self.hub.controls))

    # ------------------------------------------------------------ to the outputs
    async def _ticker(self):
        while True:
            await asyncio.sleep(1 / 30)
            st = self.hub.state.get("style")
            self.cards.style = st["style"] if st else {}
            for kind, val in self._due_words() + self.cards.tick():
                if kind == "card":
                    await self.hub.from_control({"type": "card", "card": val}, echo=True)
                elif kind == "word":
                    await self.hub.from_control({"type": "word", "i": val}, echo=True)
                else:
                    await self.hub.from_control({"type": "clear"}, echo=True)
