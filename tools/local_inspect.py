"""Print repairs and selected entity states from the local HA."""

import asyncio
import os
import pathlib
import sys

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
        await ws.send_json({"id": 1, "type": "repairs/list_issues"})
        for i in (await ws.receive_json())["result"]["issues"]:
            print(
                "REPAIR",
                i["domain"],
                i["issue_id"],
                i["severity"],
                i.get("translation_key"),
                "ignored" if i.get("ignored") else "",
            )
        await ws.send_json({"id": 2, "type": "get_states"})
        for st in (await ws.receive_json())["result"]:
            if any(k in st["entity_id"] for k in sys.argv[1:]):
                a = st["attributes"]
                print(
                    f"{st['entity_id']:55} {st['state']:>12} {a.get('unit_of_measurement', '')} {a.get('state_class', '')} {st['last_updated'][11:19]}"
                )


asyncio.run(main())
