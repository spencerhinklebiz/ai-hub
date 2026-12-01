"""MCP endpoint: lets Claude read the show and steer it (Streamable HTTP, JSON responses).

Add it to Claude as a custom connector / MCP server at  http://localhost:8765/mcp
(it only listens on this computer unless you start the assistant with --host 0.0.0.0).
"""
from __future__ import annotations

import json

from aiohttp import web

PROTOCOL = "2025-06-18"

TOOLS = [
    {"name": "get_status", "description": "What the show is doing right now: tempo, position in the phrase, "
     "section, song and key, the drop countdown, mode, what's up on the rig, and connection health.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "call_drop", "description": "Tell the assistant a drop is coming: in N bars (default: the next phrase), "
     "with a size 1-5.", "inputSchema": {"type": "object", "properties": {
         "bars": {"type": "integer", "minimum": 1, "maximum": 32}, "size": {"type": "integer", "minimum": 1, "maximum": 5}}}},
    {"name": "drop_now", "description": "It drops right now: fire the drop and take this beat as the top of a phrase.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "build_now", "description": "The build starts now; aim the drop at the next phrase top.",
     "inputSchema": {"type": "object", "properties": {"size": {"type": "integer", "minimum": 1, "maximum": 5}}}},
    {"name": "set_mode", "description": "Switch mode: opener, headliner, copilot or off.",
     "inputSchema": {"type": "object", "properties": {"mode": {"type": "string",
                                                               "enum": ["opener", "headliner", "copilot", "off"]}},
                     "required": ["mode"]}},
    {"name": "fix_grid", "description": "Correct the beat grid: one (this beat is the ONE), phrase (a phrase starts "
     "here), one_earlier / one_later (move the ONE a beat), resync, or nudge by ms.",
     "inputSchema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["one", "phrase", "one_earlier", "one_later", "resync", "nudge"]},
         "ms": {"type": "number"}}, "required": ["action"]}},
    {"name": "steer", "description": "Bigger / smaller (moves the ceiling), hold the look, blackout on/off, cull, "
     "or all_off (reset the rig).", "inputSchema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["bigger", "smaller", "hold", "blackout_on", "blackout_off",
                                               "cull", "all_off", "new_song"]}}, "required": ["action"]}},
    {"name": "fire_cue", "description": "Fire one cue by its id (see get_status 'cues').",
     "inputSchema": {"type": "object", "properties": {"cue": {"type": "string"}}, "required": ["cue"]}},
    {"name": "record", "description": "Start or stop recording the set (audio + what the assistant heard + "
     "corrections), for tuning.", "inputSchema": {"type": "object", "properties": {"on": {"type": "boolean"}},
                                                  "required": ["on"]}},
]


def _status(engine) -> dict:
    s = engine.state()
    return {"bpm": s["bpm"], "meter": f"{s['meter']}/4", "position": s["pos"]["label"], "section": s["section"],
            "song": s["song"], "drop": s["drop"], "mode": s["director"]["mode"], "ceiling": s["ceiling"],
            "up_now": s["director"]["active"], "alerts": s["director"]["alerts"],
            "grid": s["grid"], "trim_ms": s.get("trim_ms"), "timing_ms": s.get("timing_ms"),
            "connections": s.get("connections"), "recording": s.get("recording"), "errors": s.get("errors"),
            "cues": [c.id for c in engine.profile.cues]}


def _call(engine, name: str, a: dict) -> dict:
    cmd = None
    if name == "get_status":
        return _status(engine)
    if name == "call_drop":
        cmd = {"cmd": "drop", "bars": a["bars"], "size": a.get("size")} if a.get("bars") else \
            {"cmd": "drop_next", "size": a.get("size")}
    elif name == "drop_now":
        cmd = {"cmd": "drop_now"}
    elif name == "build_now":
        cmd = {"cmd": "build_now", "size": a.get("size")}
    elif name == "set_mode":
        cmd = {"cmd": "mode", "mode": a["mode"]}
    elif name == "fix_grid":
        cmd = {"one": {"cmd": "downbeat"}, "phrase": {"cmd": "phrase"}, "one_earlier": {"cmd": "one_earlier"},
               "one_later": {"cmd": "one_later"}, "resync": {"cmd": "resync"},
               "nudge": {"cmd": "nudge_ms", "ms": a.get("ms", 5)}}.get(a["action"])
    elif name == "steer":
        cmd = {"bigger": {"cmd": "bigger"}, "smaller": {"cmd": "smaller"}, "hold": {"cmd": "hold"},
               "blackout_on": {"cmd": "blackout", "on": True}, "blackout_off": {"cmd": "blackout", "on": False},
               "cull": {"cmd": "cull"}, "all_off": {"cmd": "all_off"}, "new_song": {"cmd": "new_song"}}.get(a["action"])
    elif name == "fire_cue":
        if engine.profile.cue(a["cue"]) is None:
            raise ValueError(f"no cue called {a['cue']}")
        cmd = {"cmd": "fire", "cue": a["cue"]}
    elif name == "record":
        cmd = {"cmd": "record", "on": bool(a["on"])}
    if cmd is None:
        raise ValueError(f"unknown tool or action: {name}")
    res = engine.command(cmd)
    if not res.get("ok"):
        raise ValueError(res.get("error", "failed"))
    return {"done": True, "now": _status(engine)}


def add_mcp(app: web.Application, engine) -> None:
    async def handle(request: web.Request):
        try:
            msg = await request.json()
        except json.JSONDecodeError:
            return web.json_response({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
        batch = msg if isinstance(msg, list) else [msg]
        out = []
        for m in batch:
            mid, method, params = m.get("id"), m.get("method"), m.get("params") or {}
            if mid is None:                       # a notification (e.g. notifications/initialized)
                continue
            try:
                if method == "initialize":
                    result = {"protocolVersion": params.get("protocolVersion", PROTOCOL),
                              "capabilities": {"tools": {}},
                              "serverInfo": {"name": "ldvj-assistant", "version": _version()},
                              "instructions": "Live lighting/visuals assistant. Read get_status before steering."}
                elif method == "tools/list":
                    result = {"tools": TOOLS}
                elif method == "tools/call":
                    data = _call(engine, params.get("name"), params.get("arguments") or {})
                    result = {"content": [{"type": "text", "text": json.dumps(data, default=str)}],
                              "structuredContent": data, "isError": False}
                elif method == "ping":
                    result = {}
                else:
                    out.append({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}})
                    continue
                out.append({"jsonrpc": "2.0", "id": mid, "result": result})
            except Exception as e:   # tool errors are results, so Claude can read them
                out.append({"jsonrpc": "2.0", "id": mid, "result": {
                    "content": [{"type": "text", "text": f"Error: {e}"}], "isError": True}})
        if not out:
            return web.Response(status=202)
        return web.json_response(out if isinstance(msg, list) else out[0])

    app.router.add_post("/mcp", handle)


def _version() -> str:
    from . import __version__
    return __version__
