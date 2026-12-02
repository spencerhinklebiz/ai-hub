"""The dashboard: http://localhost:8780 on the show Mac. Local only, and it refuses requests from other web pages."""
from __future__ import annotations

from pathlib import Path

from aiohttp import web

PAGE = Path(__file__).with_name("dashboard.html")


def build_app(mgr, port: int) -> web.Application:
    hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}

    @web.middleware
    async def guard(request, handler):
        # DNS-rebinding and cross-site protection: only this Mac's own address, and writes need a custom header
        # (which another site can't send without the browser asking first)
        if request.host not in hosts:
            raise web.HTTPForbidden(text="Show Mac only answers on localhost")
        if request.method == "POST" and request.headers.get("X-Show-Mac") != "1":
            raise web.HTTPForbidden(text="missing header")
        return await handler(request)

    app = web.Application(middlewares=[guard])

    async def page(request):
        return web.FileResponse(PAGE, headers={"Cache-Control": "no-store"})

    async def state(request):
        return web.json_response(mgr.state())

    async def show(request):
        b = await request.json()
        mgr.set_show(bool(b.get("on")))
        if mgr.snapshot:
            mgr.enforce(mgr.snapshot)
        return web.json_response(mgr.state())

    async def auto(request):
        b = await request.json()
        mgr.config["auto"] = bool(b.get("on"))
        mgr.save_config()
        return web.json_response(mgr.state())

    async def app_action(request):
        b = await request.json()
        try:
            mgr.set_app(str(b["app"]), str(b["action"]))
        except (KeyError, ValueError) as e:
            raise web.HTTPBadRequest(text=str(e))
        return web.json_response(mgr.state())

    async def purge(request):
        err = mgr.sys.admin("purge", True)
        mgr.note("file cache dropped (purge)" if err is None else f"purge: {err}")
        return web.json_response(mgr.state())

    app.router.add_get("/", page)
    app.router.add_get("/api/state", state)
    app.router.add_post("/api/show", show)
    app.router.add_post("/api/auto", auto)
    app.router.add_post("/api/app", app_action)
    app.router.add_post("/api/purge", purge)
    return app
