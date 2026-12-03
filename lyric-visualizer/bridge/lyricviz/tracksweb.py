"""HTTP routes for prepared tracks: upload the DJ's files, list them, review and correct the words.

Writes need the header `X-Lyricviz: 1`. Browsers won't send a custom header to another site without asking it
first (and this server never says yes), so a web page elsewhere can't upload or delete tracks behind your back.
"""
from __future__ import annotations

import asyncio
import logging
import platform
import re
import subprocess
import urllib.parse
from pathlib import Path

from aiohttp import web

from .prep import AUDIO_EXT

log = logging.getLogger("lyricviz")
HUB = web.AppKey("hub", object)


def _guard(request):
    if request.headers.get("X-Lyricviz") != "1":
        raise web.HTTPForbidden(text="missing X-Lyricviz header")


def _lib(request):
    lib = request.app[HUB].library
    if lib is None:
        raise web.HTTPNotFound(text="prepared tracks are off (started with --no-tracks)")
    return lib


def safe_name(name: str) -> str:
    name = Path(urllib.parse.unquote(str(name or ""))).name.strip()
    name = re.sub(r"[\x00-\x1f/\\:]", "_", name)
    if not name or name.startswith(".") or Path(name).suffix.lower() not in AUDIO_EXT:
        raise web.HTTPBadRequest(text=f"{name or 'file'}: not an audio file ({', '.join(sorted(AUDIO_EXT))})")
    return name[:180]


def choose_folder() -> str | None:
    """Open the computer's own folder picker (only works when the page is on this computer)."""
    system = platform.system()
    try:
        if system == "Darwin":
            r = subprocess.run(["osascript", "-e", 'POSIX path of (choose folder with prompt "Choose the folder with the DJ\'s tracks")'],
                               capture_output=True, text=True, timeout=600)
            return r.stdout.strip() or None
        if system == "Windows":
            ps = ("Add-Type -AssemblyName System.Windows.Forms; $f = New-Object System.Windows.Forms.FolderBrowserDialog; "
                  "$f.Description = 'Choose the folder with the DJ''s tracks'; if ($f.ShowDialog() -eq 'OK') { $f.SelectedPath }")
            r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps], capture_output=True, text=True, timeout=600)
            return r.stdout.strip() or None
    except Exception as e:
        log.warning("folder picker failed: %s", e)
    return None


def add_track_routes(app: web.Application, hub):
    app[HUB] = hub

    async def list_tracks(request):
        lib = _lib(request)
        return web.json_response({"tracks": lib.list(), "folder": str(lib.dir),
                                  "musixmatch": bool(lib.settings.get("musixmatch_key")),
                                  "lrclib": bool(lib.settings.get("lrclib", True))})

    async def upload(request):
        _guard(request)
        lib = _lib(request)
        added = []
        reader = await request.multipart()
        async for part in reader:
            if part.name != "file" or not part.filename:
                continue
            name = safe_name(part.filename)
            dest = lib.dir / "audio" / name
            size = 0
            with open(dest, "wb") as f:
                while chunk := await part.read_chunk(1 << 20):
                    size += len(chunk)
                    if size > 1 << 30:
                        raise web.HTTPRequestEntityTooLarge(max_size=1 << 30, actual_size=size)
                    f.write(chunk)
            added.append(await asyncio.to_thread(lib.add_file, dest))
        return web.json_response({"added": added})

    async def add_folder(request):
        _guard(request)
        lib = _lib(request)
        body = await request.json() if request.can_read_body else {}
        folder = body.get("path") or await asyncio.to_thread(choose_folder)
        if not folder:
            return web.json_response({"added": [], "cancelled": True})
        p = Path(folder).expanduser()
        if not p.is_dir():
            raise web.HTTPBadRequest(text=f"Not a folder: {folder}")
        added = await asyncio.to_thread(lib.add_folder, p)
        return web.json_response({"added": added, "folder": str(p)})

    async def get_track(request):
        lib = _lib(request)
        d = lib.get(request.match_info["id"])
        if not d:
            raise web.HTTPNotFound()
        from .prep import text_of
        return web.json_response(lib.summary(d) | {"text": text_of(d.get("words") or []),
                                                   "timed": [{"t": w["t"], "text": w["text"], "line": w["line"]} for w in d.get("words") or []]})

    async def edit_track(request):
        _guard(request)
        lib = _lib(request)
        tid = request.match_info["id"]
        if not lib.get(tid):
            raise web.HTTPNotFound()
        b = await request.json()
        res = await asyncio.to_thread(lib.edit, tid, text=b.get("text"), artist=b.get("artist"), title=b.get("title"),
                                      relookup=bool(b.get("relookup")))
        return web.json_response(res)

    async def delete_track(request):
        _guard(request)
        lib = _lib(request)
        await asyncio.to_thread(lib.remove, request.match_info["id"])
        return web.json_response({"ok": True})

    async def settings(request):
        _guard(request)
        lib = _lib(request)
        b = await request.json()
        kw = {}
        if "musixmatch_key" in b:
            kw["musixmatch_key"] = str(b["musixmatch_key"] or "").strip()
        if "lrclib" in b:
            kw["lrclib"] = bool(b["lrclib"])
        lib.save_settings(**kw)
        return web.json_response({"musixmatch": bool(lib.settings.get("musixmatch_key")), "lrclib": lib.settings.get("lrclib", True)})

    app.router.add_get("/api/tracks", list_tracks)
    app.router.add_post("/api/tracks", upload)
    app.router.add_post("/api/tracks/folder", add_folder)
    app.router.add_post("/api/tracks/settings", settings)
    app.router.add_get("/api/tracks/{id}", get_track)
    app.router.add_post("/api/tracks/{id}", edit_track)
    app.router.add_delete("/api/tracks/{id}", delete_track)
