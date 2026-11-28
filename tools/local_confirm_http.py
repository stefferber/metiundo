"""Confirm (promote) a pending HTTP config on HA >= 2026.x so it does not auto-revert."""

import asyncio
import os
import pathlib

import aiohttp

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOKEN = (
    (ROOT / os.environ.get("HA_CONFIG", "ha_config") / ".access_token")
    .read_text()
    .strip()
)


async def main():
    async with (
        aiohttp.ClientSession() as s,
        s.ws_connect("http://127.0.0.1:8123/api/websocket") as ws,
    ):
        await ws.receive_json()
        await ws.send_json({"type": "auth", "access_token": TOKEN})
        await ws.receive_json()
        for i, t in enumerate(("http/config", "http/config/promote", "http/config"), 1):
            await ws.send_json({"id": i, "type": t})
            r = await ws.receive_json()
            print(
                t,
                r.get("success"),
                r.get("error")
                or {
                    k: v
                    for k, v in (r.get("result") or {}).items()
                    if k in ("active_config_type", "revert_deadline")
                },
            )


asyncio.run(main())
