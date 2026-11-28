"""Print metiundo statistics from a running local HA via websocket."""

import asyncio
import os
import pathlib

import aiohttp

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _env(key: str, default: str | None = None) -> str:
    """Read a setting from the environment or the project's .env file."""
    dotenv = ROOT / ".env"
    if key not in os.environ and dotenv.exists():
        for line in dotenv.read_text().splitlines():
            if line.startswith(key + "="):
                return line.split("=", 1)[1]
    value = os.environ.get(key, default)
    if value is None:
        raise SystemExit(f"Set {key} in the environment or in .env")
    return value


METER = _env("METIUNDO_METER")  # meter number (sensorIdentifier), e.g. 1LGZ...
CFG = ROOT / os.environ.get("HA_CONFIG", "ha_config")
TOKEN = (CFG / ".access_token").read_text().strip()


async def main():
    async with (
        aiohttp.ClientSession() as s,
        s.ws_connect("http://127.0.0.1:8123/api/websocket") as ws,
    ):
        await ws.receive_json()
        await ws.send_json({"type": "auth", "access_token": TOKEN})
        await ws.receive_json()
        n = 0

        async def call(msg):
            nonlocal n
            n += 1
            await ws.send_json({"id": n, **msg})
            while True:
                r = await ws.receive_json()
                if r.get("id") == n:
                    return r

        r = await call({"type": "recorder/list_statistic_ids"})
        print(
            "list_statistic_ids:",
            r.get("success"),
            r.get("error"),
            [
                (i["statistic_id"], i.get("has_sum"), i.get("unit_class"))
                for i in r.get("result", [])
                if "metiundo" in i["statistic_id"]
            ],
        )
        r = await call(
            {
                "type": "recorder/statistics_during_period",
                "start_time": "2026-11-21T23:00:00Z",
                "statistic_ids": [
                    f"metiundo:{METER.lower()}_consumption",
                    f"metiundo:{METER.lower()}_production",
                ],
                "period": "day",
                "types": ["change", "sum"],
            }
        )
        print("daily:", r.get("success"), r.get("error"))
        for sid, rows in (r.get("result") or {}).items():
            print(
                " ",
                sid,
                [round(x.get("change") or 0, 2) for x in rows],
                "sum",
                round(rows[-1]["sum"], 3),
            )


asyncio.run(main())
