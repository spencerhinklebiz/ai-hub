"""OSC: lyrics out to the Resolume plugin (UDP 7400), commands in from Resolume and the plugin (UDP 7401).

Out (to every plugin that said hello, and 127.0.0.1:7400):
  /lyric/card  ,sssss  id  words(space separated)  font  layout(word|phrase|line)  emph("0110")
  /lyric/word  ,i      index of the last word sung (-1 = none yet)
  /lyric/clear
  /lyric/style ,sssssffffs  case reveal anim color accent  size pulse glow margin motion(center|kinetic)
  /lyric/level ,f      0..1 (music level, for pulse)

In:
  /lyric/next /lyric/prev /lyric/tap /lyric/play /lyric/pause /lyric/toggle /lyric/restart
  /lyric/nudge f (seconds)   /lyric/mode s (auto|phrase|word|line)   /lyric/font s|i   /lyric/pack s
  /lyric/fontmode s (pack|single|shuffle)   /lyric/style/<key> value
  /lyric/song/next /lyric/song/prev (setlist)   /lyric/hide (toggle)   /lyric/hide/set i (1 hide, 0 show)
  /lyric/clean s (off|mask|skip)
  /lyric/hello [i port]  a plugin announcing itself: it gets the lyrics from then on
A button press from Resolume sends 1 then 0: the 0 is ignored.
"""
from __future__ import annotations

import asyncio
import logging
import time

from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import AsyncIOOSCUDPServer
from pythonosc.udp_client import SimpleUDPClient

log = logging.getLogger("lyricviz")


class OSCOut:
    def __init__(self, targets=(("127.0.0.1", 7400),)):
        self.targets: dict[tuple, SimpleUDPClient] = {}
        self.seen: dict[tuple, float] = {}
        for host, port in targets:
            self.add(host, port, permanent=True)

    def add(self, host, port, permanent=False):
        key = (host, int(port))
        if key not in self.targets:
            self.targets[key] = SimpleUDPClient(host, int(port))
            log.info("sending lyrics to plugin at %s:%s", host, port)
        self.seen[key] = float("inf") if permanent else time.monotonic()

    def _send(self, addr, args):
        now = time.monotonic()
        for key, client in list(self.targets.items()):
            if now - self.seen.get(key, 0) > 600:  # a plugin we haven't heard from in 10 minutes
                del self.targets[key]
                continue
            try:
                client.send_message(addr, args)
            except OSError:
                pass

    def card(self, card):
        words = card["words"]
        self._send("/lyric/card", [str(card.get("id", "")), " ".join(w["text"].replace(" ", "") for w in words),
                                   card.get("font", "Anton"), card.get("layout", "phrase"),
                                   "".join("1" if w.get("emph") else "0" for w in words)])

    def word(self, i):
        self._send("/lyric/word", [int(i)])

    def clear(self):
        self._send("/lyric/clear", [])

    def level(self, v):
        self._send("/lyric/level", [float(v)])

    def style(self, s):
        self._send("/lyric/style", [str(s.get("case", "upper")), str(s.get("reveal", "build")), str(s.get("anim", "pop")),
                                    str(s.get("color", "#ffffff")), str(s.get("accent", "#ffd23f")),
                                    float(s.get("size", 0.9)), float(s.get("pulse", 0.5)), float(s.get("glow", 0)),
                                    float(s.get("margin", 0.07)), str(s.get("motion", "center"))])


def _pressed(args):
    """Resolume buttons send 1.0 on press and 0.0 on release."""
    return not args or not isinstance(args[0], (int, float)) or args[0] != 0


def build_dispatcher(hub, loop) -> Dispatcher:
    d = Dispatcher()

    def run(coro):
        loop.create_task(coro)  # the asyncio OSC server calls handlers on the event loop

    def simple(cmd):
        def h(addr, *args):
            if _pressed(args):
                run(hub.command(cmd))
        return h

    for cmd in ("next", "prev", "tap", "play", "pause", "toggle", "restart"):
        d.map(f"/lyric/{cmd}", simple(cmd))

    d.map("/lyric/song/next", simple("nextSong"))
    d.map("/lyric/song/prev", simple("prevSong"))

    d.map("/lyric/hide", simple("hide"))  # a button: each press toggles (release is ignored)

    def hide_set(addr, *args):
        if args:
            v = args[0]
            on = str(v).lower() not in ("0", "0.0", "false", "off", "")
            run(hub.command("hide", 1 if on else 0))
    d.map("/lyric/hide/set", hide_set)  # /lyric/hide/set 1 hides, 0 shows
    d.map("/lyric/clean", lambda a, *args: args and run(hub.command("clean", str(args[0]))))

    d.map("/lyric/nudge", lambda a, *args: args and run(hub.command("nudge", float(args[0]))))
    d.map("/lyric/mode", lambda a, *args: args and run(hub.command("mode", str(args[0]))))
    d.map("/lyric/pack", lambda a, *args: args and run(hub.command("pack", str(args[0]))))
    d.map("/lyric/fontmode", lambda a, *args: args and run(hub.command("fontMode", str(args[0]))))

    def font(addr, *args):
        if not args:
            return
        v = args[0]
        if isinstance(v, float) and 0 <= v <= 1 and v != int(v):
            v = int(v * 15.999)  # a 0..1 slider picks across the 16 bundled fonts
        run(hub.command("font", int(v) if isinstance(v, (int, float)) else str(v)))
    d.map("/lyric/font", font)

    def style(addr, *args):
        key = addr.rsplit("/", 1)[-1]
        if args:
            run(hub.command("style", args[0], key=key))
    d.map("/lyric/style/*", style)

    def hello(client_addr, addr, *args):
        host = client_addr[0]
        port = int(args[0]) if args and isinstance(args[0], (int, float)) and args[0] > 0 else 7400
        if hub.osc:
            hub.osc.add(host, port)
        hub.replay_to_plugin()
    d.map("/lyric/hello", hello, needs_reply_address=True)
    return d


async def start_osc_in(hub, host="0.0.0.0", port=7401):
    loop = asyncio.get_running_loop()
    server = AsyncIOOSCUDPServer((host, port), build_dispatcher(hub, loop), loop)
    transport, _ = await server.create_serve_endpoint()
    return transport
