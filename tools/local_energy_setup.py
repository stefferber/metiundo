"""Configure the local HA Energy dashboard with metiundo statistics and validate."""

import asyncio
import json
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
        print("auth:", (await ws.receive_json())["type"])
        n = 0

        async def call(msg):
            nonlocal n
            n += 1
            await ws.send_json({"id": n, **msg})
            while True:
                r = await ws.receive_json()
                if r.get("id") == n:
                    return r

        ids = (
            await call({"type": "recorder/list_statistic_ids", "statistic_type": "sum"})
        )["result"]
        print(
            "statistics:",
            [
                i["statistic_id"]
                for i in ids
                if i["statistic_id"].startswith("metiundo")
                or METER.lower() in i["statistic_id"]
            ],
        )
        # Flat WE 5: 1.8.0 = import from grid, 2.8.0 = Balkonkraftwerk surplus fed into the grid.
        # Solar = APsystems inverter lifetime production. HA then computes
        # home consumption = import + solar - export.
        imp, exp = (
            f"metiundo:{METER.lower()}_consumption",
            f"metiundo:{METER.lower()}_production",
        )
        solar = {
            "type": "solar",
            "stat_energy_from": os.environ.get(
                "SOLAR_ENERGY_ENTITY", "sensor.solar_total_lifetime_production"
            ),
            "config_entry_solar_forecast": None,
            "name": "Balkonkraftwerk (APsystems)",
        }
        unified = {
            "type": "grid",
            "name": "Flat WE 5 (metiundo)",
            "stat_energy_from": imp,
            "stat_energy_to": exp,
            "cost_adjustment_day": 0,
        }
        legacy = {
            "type": "grid",
            "cost_adjustment_day": 0,
            "flow_from": [
                {
                    "stat_energy_from": imp,
                    "stat_cost": None,
                    "entity_energy_price": None,
                    "number_energy_price": None,
                }
            ],
            "flow_to": [
                {
                    "stat_energy_to": exp,
                    "stat_compensation": None,
                    "entity_energy_price": None,
                    "number_energy_price": None,
                }
            ],
        }
        for source in (unified, legacy):
            r = await call(
                {
                    "type": "energy/save_prefs",
                    "energy_sources": [source, solar],
                    "device_consumption": [],
                }
            )
            if r["success"]:
                break
        print(
            "save_prefs:",
            r["success"],
            "format:",
            "unified" if source is unified else "legacy",
            r.get("error"),
        )
        # Remove recorder statistics left over from when the live sensors had a state_class.
        old = [
            i["statistic_id"]
            for i in ids
            if i["statistic_id"].startswith("sensor.")
            and METER.lower() in i["statistic_id"]
        ]
        if old:
            r = await call({"type": "recorder/clear_statistics", "statistic_ids": old})
            print("cleared old sensor statistics:", old, r["success"])
        r = await call({"type": "energy/validate"})
        print("validate:", json.dumps(r["result"]))


asyncio.run(main())
