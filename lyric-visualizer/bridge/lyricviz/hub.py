"""The hub: the phone app (control) sends cards; outputs, NDI and the Resolume plugin receive them.
Commands (next, tap, font...) from Resolume/OSC/the plugin go back to the control app."""
from __future__ import annotations

import asyncio
import base64
import json
import logging

log = logging.getLogger("lyricviz")

CARD_FIELDS = ("id", "layout", "font", "chorus", "words")
COMMANDS = {"next", "prev", "tap", "play", "pause", "toggle", "restart", "nudge", "mode", "font", "pack", "fontMode", "style",
            "nextSong", "prevSong", "hide", "clean"}


def clean_card(card: dict) -> dict | None:
    if not isinstance(card, dict) or not isinstance(card.get("words"), list):
        return None
    words = [{"text": str(w.get("text", ""))[:80], "emph": bool(w.get("emph"))}
             for w in card["words"][:24] if isinstance(w, dict) and str(w.get("text", "")).strip()]
    if not words:
        return None
    out = {k: card.get(k) for k in CARD_FIELDS}
    out["words"] = words
    out["layout"] = out["layout"] if out["layout"] in ("word", "phrase", "line") else "phrase"
    out["font"] = str(out.get("font") or "Anton")[:80]
    return out


class Hub:
    def __init__(self, scene=None, osc=None, fontbook=None, font_dir=None, imaginer=None):
        self.scene = scene
        self.osc = osc
        self.fontbook = fontbook
        self.font_dir = font_dir
        self.controls: set = set()
        self.outputs: set = set()
        self.state: dict = {"style": None, "card": None, "word": None}
        self.fonts: dict = {}  # name -> message (custom fonts, replayed to new outputs)
        self.imaginer = imaginer  # sandbox: room conversations -> images (imagine.py)

    # ---------------------------------------------------- websocket clients
    async def join(self, ws, role: str):
        (self.outputs if role == "output" else self.controls).add(ws)
        if role == "output":
            for m in list(self.fonts.values()) + [self.state[k] for k in ("style", "card", "word") if self.state[k]]:
                await self._send(ws, m)
        if self.imaginer:
            for m in self.imaginer.replay():
                await self._send(ws, m)

    def leave(self, ws):
        self.controls.discard(ws)
        self.outputs.discard(ws)

    async def _send(self, ws, msg):
        try:
            await ws.send_str(json.dumps(msg))
        except Exception:
            self.leave(ws)

    async def broadcast(self, msg, targets):
        await asyncio.gather(*(self._send(ws, msg) for ws in list(targets)))

    # ---------------------------------------------------- from the control app
    async def from_control(self, msg: dict):
        t = msg.get("type")
        if isinstance(t, str) and t.startswith("imagine:"):
            if self.imaginer:
                await self.imaginer.handle(msg)
            return
        if t == "card":
            card = clean_card(msg.get("card"))
            if not card:
                return
            msg = {"type": "card", "card": card}
            self.state.update(card=msg, word=None)
            if self.scene:
                self.scene.show_card(card)
            if self.osc:
                self.osc.card(card)
        elif t == "word":
            i = int(msg.get("i", -1))
            msg = {"type": "word", "i": i}
            self.state["word"] = msg
            if self.scene:
                self.scene.set_word(i)
            if self.osc:
                self.osc.word(i)
        elif t == "clear":
            self.state.update(card=None, word=None)
            if self.scene:
                self.scene.show_card(None)
            if self.osc:
                self.osc.clear()
        elif t == "style":
            style = msg.get("style") or {}
            msg = {"type": "style", "style": style}
            self.state["style"] = msg
            if self.scene:
                self.scene.set_style(style)
            if self.osc:
                self.osc.style(style)
        elif t == "level":
            v = max(0.0, min(1.0, float(msg.get("v", 0))))
            msg = {"type": "level", "v": v}
            if self.scene:
                self.scene.set_level(v)
            if self.osc:
                self.osc.level(v)
        elif t == "font":
            self.add_font(msg)
        else:
            return
        await self.broadcast(msg, self.outputs)

    def add_font(self, msg):
        name = str(msg.get("name", ""))[:80].strip()
        try:
            data = base64.b64decode(msg.get("data", ""), validate=True)
        except Exception:
            return
        if not name or not data or len(data) > 20_000_000 or data[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"wOFF", b"wOF2"):
            log.warning("ignored a font that isn't a TrueType/OpenType file: %s", name)
            return
        if self.fontbook and self.font_dir and data[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
            p = self.fontbook.add(name, str(msg.get("file") or name + ".ttf"), data, self.font_dir)
            log.info("saved font %s -> %s", name, p)
            if self.scene:
                self.scene.forget_font(name)
        self.fonts[name] = {"type": "font", "name": name, "data": msg.get("data")}

    # ---------------------------------------------------- to the control app
    async def command(self, cmd: str, value=None, key=None):
        if cmd not in COMMANDS:
            return
        m = {"type": "command", "cmd": cmd}
        if value is not None:
            m["value"] = value
        if key is not None:
            m["key"] = key
        await self.broadcast(m, self.controls)

    def replay_to_plugin(self):
        if not self.osc:
            return
        if self.state["style"]:
            self.osc.style(self.state["style"]["style"])
        if self.state["card"]:
            self.osc.card(self.state["card"]["card"])
        if self.state["word"]:
            self.osc.word(self.state["word"]["i"])


    # ---------------------------------------------------- sandbox
    async def imagine_broadcast(self, msg, to="all"):
        targets = self.controls if to == "controls" else self.outputs if to == "outputs" else self.controls | self.outputs
        await self.broadcast(msg, targets)

    async def imagine_card(self, card):
        await self.from_control({"type": "card", "card": card} if card else {"type": "clear"})
