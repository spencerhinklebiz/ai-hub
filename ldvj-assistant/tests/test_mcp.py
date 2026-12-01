"""The assistant's MCP endpoint."""
import asyncio

from aiohttp.test_utils import TestClient, TestServer

from ldvj.engine import Engine
from ldvj.server import make_app


def test_mcp_tools(profile):
    async def go():
        eng = Engine(profile, dry_run=True)
        client = TestClient(TestServer(make_app(eng)))
        await client.start_server()

        async def rpc(method, params=None, mid=1):
            r = await client.post("/mcp", json={"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}})
            return await r.json()
        try:
            init = await rpc("initialize", {"protocolVersion": "2025-06-18"})
            assert init["result"]["serverInfo"]["name"] == "ldvj-assistant"
            r = await client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
            assert r.status == 202
            names = {t["name"] for t in (await rpc("tools/list"))["result"]["tools"]}
            assert {"get_status", "call_drop", "drop_now", "build_now", "fix_grid", "steer", "set_mode"} <= names
            st = (await rpc("tools/call", {"name": "get_status"}))["result"]["structuredContent"]
            assert "bpm" in st and "position" in st and "stage_party" in st["cues"]
            res = (await rpc("tools/call", {"name": "call_drop", "arguments": {"bars": 4, "size": 5}}))["result"]
            assert not res["isError"] and res["structuredContent"]["now"]["drop"]["size"] == 5
            res = (await rpc("tools/call", {"name": "set_mode", "arguments": {"mode": "copilot"}}))["result"]
            assert eng.director.mode == "copilot"
            bad = (await rpc("tools/call", {"name": "fire_cue", "arguments": {"cue": "nope"}}))["result"]
            assert bad["isError"] and "no cue" in bad["content"][0]["text"]
            assert (await rpc("whatever"))["error"]["code"] == -32601
        finally:
            await client.close()
    asyncio.run(go())
