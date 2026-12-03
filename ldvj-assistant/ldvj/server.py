"""Local control surface: a web page on http://localhost:8765 that talks to the engine."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import tempfile
from pathlib import Path

from aiohttp import WSMsgType, web

from . import ocr, rigbuild, updater
from .connect import (
    match_names,
    names_from_lightkey_project,
    resolume_cues_from_layers,
    save_assignments,
)
from .engine import Engine
from .mcp import add_mcp
from .outputs import lightkey_address, parse_lightkey_address
from .timecoder import export_csv, export_midi, load_audio, timecode

log = logging.getLogger("ldvj.server")
WEB = Path(__file__).parent / "web"
MY_RIG = Path(__file__).resolve().parent.parent / "profiles" / "my-rig.yaml"
DEFAULT_PROFILE = Path(__file__).resolve().parent.parent / "profiles" / "default.yaml"


def make_app(engine: Engine) -> web.Application:
    app = web.Application(client_max_size=300 * 1024 * 1024)
    out_dir = Path(tempfile.mkdtemp(prefix="ldvj-timecode-"))

    async def index(_):
        return web.FileResponse(WEB / "index.html")

    async def info(_):
        return web.json_response({**engine.info(), "channel": updater.channel()})

    async def ws(request):
        sock = web.WebSocketResponse(heartbeat=10)
        await sock.prepare(request)

        async def pump():
            while not sock.closed:
                await sock.send_str(json.dumps({"type": "state", "state": engine.state()}))
                await asyncio.sleep(0.05)
        task = asyncio.create_task(pump())
        try:
            async for msg in sock:
                if msg.type == WSMsgType.TEXT:
                    try:
                        res = engine.command(json.loads(msg.data))
                    except Exception as e:  # a bad command must never stop the show
                        log.exception("command failed")
                        res = {"ok": False, "error": str(e)}
                    if not res.get("ok"):
                        await sock.send_str(json.dumps({"type": "error", "error": res.get("error")}))
        finally:
            task.cancel()
        return sock

    async def timecode_upload(request):
        reader = await request.multipart()
        fields = {}
        src = None
        async for part in reader:
            if part.name == "file":
                raw = Path(part.filename or "song.wav").name
                name = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("._") or "song.wav"
                src = out_dir / name
                with src.open("wb") as fh:
                    while chunk := await part.read_chunk():
                        fh.write(chunk)
            else:
                fields[part.name] = (await part.text()).strip()
        if src is None:
            return web.json_response({"error": "no file"}, status=400)

        def run():
            y, sr = load_audio(src)
            res = timecode(
                y, sr, engine.profile,
                mode=fields.get("mode") or "headliner",
                intensity=int(fields.get("intensity") or 5),
                bpm=float(fields["bpm"]) if fields.get("bpm") else None,
                first_downbeat=float(fields["downbeat"]) if fields.get("downbeat") else None,
                meter=int(fields["meter"]) if fields.get("meter") in ("3", "4") else "auto",
            )
            mid = export_midi(res, engine.profile, out_dir / f"{src.stem}.cues.mid")
            csvp = export_csv(res, engine.profile, out_dir / f"{src.stem}.cues.csv")
            return res, mid, csvp
        try:
            res, mid, csvp = await asyncio.get_running_loop().run_in_executor(None, run)
        except Exception as e:
            log.exception("timecode failed")
            return web.json_response({"error": f"couldn't read or analyse that file: {e}"}, status=400)
        body = res.to_dict()
        body["files"] = {"midi": f"/files/{mid.name}", "csv": f"/files/{csvp.name}"}
        return web.json_response(body)

    async def files(request):
        p = out_dir / Path(request.match_info["name"]).name
        if not p.exists():
            raise web.HTTPNotFound()
        return web.FileResponse(p, headers={"Content-Disposition": f'attachment; filename="{p.name}"'})

    app.router.add_get("/", index)
    app.router.add_get("/api/info", info)
    app.router.add_get("/ws", ws)
    app.router.add_post("/api/timecode", timecode_upload)
    app.router.add_get("/files/{name}", files)

    # ---- check for updates
    async def update_check(_):
        res = await asyncio.get_running_loop().run_in_executor(None, updater.check)
        return web.json_response(res)

    async def update_token(request):
        body = await request.json()
        token = (body.get("token") or "").strip()
        if not token:
            return web.json_response({"error": "Paste a token first."}, status=400)
        try:
            updater.save_token(token)
        except Exception as e:
            return web.json_response({"error": f"Couldn't save the token: {e}"}, status=500)
        res = await asyncio.get_running_loop().run_in_executor(None, updater.check)
        return web.json_response(res)

    async def update_install(_):
        try:
            res = await asyncio.get_running_loop().run_in_executor(None, updater.install)
        except updater.UpdateError as e:
            return web.json_response({"error": str(e)}, status=400)
        except Exception as e:
            log.exception("update failed")
            return web.json_response({"error": f"The update failed: {e}"}, status=500)

        def relaunch():
            engine.stop()          # let go of the MIDI port and audio before the new version opens them
            updater.restart()
        asyncio.get_running_loop().call_later(1.0, relaunch)
        return web.json_response({**res, "restarting": True})

    # ---- Setup: the assistant makes (and tests) its own assignments
    def _setup_rows():
        prof = engine.profile
        rows = []
        for c in prof.cues:
            if not c.group.startswith("lk_"):
                continue
            lk = c.lightkey or {}
            rows.append({"id": c.id, "name": c.name, "group": c.group, "mode": prof.group_mode(c.group),
                         "lightkey": lk.get("cue") or lk.get("palette") or "", "page": lk.get("page", "*"),
                         "address": lightkey_address(lk, "activate") if lk else ""})
        return rows

    async def setup_get(_):
        lk = engine.profile.outputs.get("lightkey") or {}
        return web.json_response({"via": lk.get("via", "osc"), "rows": _setup_rows(),
                                  "profile": str(engine.profile_path or ""),
                                  "readers": {"mac": ocr.mac_available(), "claude": ocr.claude_available()}})

    async def setup_test(request):
        body = await request.json()
        cue = engine.profile.cue(body.get("cue", ""))
        if cue is None:
            return web.json_response({"error": "no such cue"}, status=400)
        trial = parse_lightkey_address(body.get("text", "")) if body.get("text") is not None else None
        saved = cue.lightkey
        if trial:
            cue.lightkey = trial
        engine.router.fire(cue, "setup test")
        sent = engine.router.log[0]["sent"]

        def let_go():
            engine.router.release(cue, "setup test")
            cue.lightkey = saved
        asyncio.get_running_loop().call_later(float(body.get("seconds", 1.5)), let_go)
        return web.json_response({"sent": sent})

    async def setup_save(request):
        body = await request.json()
        assign = {cid: parse_lightkey_address(text) for cid, text in (body.get("lightkey") or {}).items()}
        res = None
        r = body.get("resolume")
        if r:
            try:
                layers = await asyncio.get_running_loop().run_in_executor(None, engine.resolume.layers)
            except Exception as e:
                return web.json_response({"error": f"couldn't read Resolume: {e}"}, status=400)
            res = resolume_cues_from_layers(layers, r.get("bg_layer"), {k: v for k, v in (r.get("top") or {}).items() if v},
                                            r.get("top_layer"))
        src = Path(engine.profile_path) if engine.profile_path else DEFAULT_PROFILE
        out = save_assignments(src, MY_RIG, assign, res)
        engine.reload_profile(out)
        return web.json_response({"saved": str(out), "rows": _setup_rows()})

    async def resolume_layers(_):
        if engine.resolume is None:
            return web.json_response({"error": "Resolume's API isn't set up in the profile (outputs: resolume_api)"},
                                     status=400)
        try:
            layers = await asyncio.get_running_loop().run_in_executor(None, engine.resolume.layers)
        except Exception as e:
            return web.json_response({"error": f"couldn't reach Resolume ({e}). In Resolume: Preferences > "
                                               "Webserver, turn on the webserver (port 8080)."}, status=400)
        return web.json_response({"layers": layers})

    # ---- automated learning
    async def learn_start(request):
        body = await request.json()
        engine.learner.start(body.get("mode", "check"), body.get("ids"))
        return web.json_response(engine.learner.status())

    async def learn_answer(request):
        body = await request.json()
        engine.learner.answer(body.get("ok"))
        return web.json_response(engine.learner.status())

    async def learn_stop(_):
        engine.learner.stop()
        return web.json_response(engine.learner.status())

    async def learn_status(_):
        return web.json_response(engine.learner.status())

    app.router.add_post("/api/learn/start", learn_start)
    app.router.add_post("/api/learn/answer", learn_answer)
    app.router.add_post("/api/learn/stop", learn_stop)
    app.router.add_get("/api/learn/status", learn_status)
    async def setup_match(request):
        """Paste names / OSC addresses, or upload a .lightkeyproj: pair them with our cues."""
        if request.content_type.startswith("multipart/"):
            reader = await request.multipart()
            data = b""
            async for part in reader:
                if part.name == "file":
                    data = await part.read(decode=False)
            names = names_from_lightkey_project(data)
            source = "project"
        else:
            body = await request.json()
            names = [x for x in (body.get("text") or "").splitlines() if x.strip()]
            source = "pasted"
        rows = _setup_rows()
        return web.json_response({"source": source, "found": len(names), "names": names[:500],
                                  "matches": match_names(rows, names)})

    async def setup_screenshot(request):
        """A screenshot of your Lightkey cues: read the names off it and pair them with our cues."""
        reader, data = "auto", b""
        reader_obj = await request.multipart()
        async for part in reader_obj:
            if part.name == "file":
                data = await part.read(decode=False)
            elif part.name == "reader":
                reader = (await part.text()).strip() or "auto"
        if not data:
            return web.json_response({"error": "no picture came through"}, status=400)
        try:
            res = await asyncio.get_running_loop().run_in_executor(None, ocr.read_screenshot, data, reader)
        except ocr.OCRUnavailable as e:
            return web.json_response({"error": str(e), "unavailable": True}, status=400)
        except Exception as e:      # a bad picture, the network, the API: say what happened
            log.warning("screenshot reading failed: %s", e)
            return web.json_response({"error": str(e)}, status=400)
        cands = res["candidates"]
        return web.json_response({"source": "screenshot", "reader": res["reader"], "found": len(cands),
                                  "names": [c["name"] for c in cands][:500], "frames": res["frames"],
                                  "truncated": [c["name"] for c in cands if c["truncated"]],
                                  "matches": match_names(_setup_rows(), cands),
                                  "rig": rigbuild.build_rig(res["frames"])})

    async def setup_rig_preview(request):
        """Your frames (from a screenshot, or typed) -> groups and cues the way you laid them out."""
        body = await request.json()
        return web.json_response(rigbuild.build_rig(body.get("frames") or []))

    async def setup_rig_save(request):
        """Save the reviewed layout as my-rig.yaml and drive the show with it from now on."""
        body = await request.json()
        plan = body.get("plan") or {}
        if not plan.get("groups"):
            return web.json_response({"error": "nothing to save: read a screenshot first"}, status=400)
        src = Path(engine.profile_path) if engine.profile_path else DEFAULT_PROFILE
        out = rigbuild.save_rig(plan, src, MY_RIG)
        engine.reload_profile(out)
        n = sum(len(g["cues"]) for g in plan["groups"])
        return web.json_response({"saved": str(out), "groups": len(plan["groups"]), "cues": n, "rows": _setup_rows()})

    async def setup_claude_key(request):
        body = await request.json()
        key = (body.get("key") or "").strip()
        if not key:
            return web.json_response({"error": "paste the key first"}, status=400)
        await asyncio.get_running_loop().run_in_executor(None, ocr.save_api_key, key)
        return web.json_response({"ok": True, "claude": ocr.claude_available()})

    add_mcp(app, engine)
    app.router.add_post("/api/setup/screenshot", setup_screenshot)
    app.router.add_post("/api/setup/claude-key", setup_claude_key)
    app.router.add_post("/api/setup/rig/preview", setup_rig_preview)
    app.router.add_post("/api/setup/rig/save", setup_rig_save)
    app.router.add_post("/api/setup/match", setup_match)
    app.router.add_get("/api/setup", setup_get)
    app.router.add_post("/api/setup/test", setup_test)
    app.router.add_post("/api/setup/save", setup_save)
    app.router.add_get("/api/resolume/layers", resolume_layers)
    async def update_channel(request):
        body = await request.json()
        updater.set_channel(body.get("channel", "stable"))
        res = await asyncio.get_running_loop().run_in_executor(None, updater.check)
        return web.json_response(res)

    app.router.add_post("/api/update/channel", update_channel)
    app.router.add_get("/api/update/check", update_check)
    app.router.add_post("/api/update/token", update_token)
    app.router.add_post("/api/update/install", update_install)
    app.router.add_static("/static", WEB)

    async def on_start(_):
        await engine.start()

    async def on_stop(_):
        engine.stop()
    app.on_startup.append(on_start)
    app.on_shutdown.append(on_stop)
    return app
