"""Analyse metiundo delivery delays and data anomalies for one meter (stdlib only)."""

import datetime as dt
import json
import os
import pathlib
import sys
import urllib.request

B = "https://api.metiundo.de/v1"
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
env = dict(
    l.split("=", 1) for l in (ROOT / ".env").read_text().splitlines() if "=" in l
)
TZ = dt.timezone(dt.timedelta(hours=1))  # CET


def req(m, p, body=None, tok=None):
    r = urllib.request.Request(
        B + p,
        method=m,
        data=json.dumps(body).encode() if body else None,
        headers={
            "Content-Type": "application/json",
            **({"Authorization": "Bearer " + tok} if tok else {}),
        },
    )
    return json.loads(urllib.request.urlopen(r, timeout=60).read())


tok = req(
    "POST",
    "/auth/login",
    {"email": env["METIUNDO_USERNAME"], "password": env["METIUNDO_PASSWORD"]},
)["tokens"]["accessToken"]
mp = [
    m for m in req("GET", "/meteringpoints", tok=tok) if m["sensorIdentifier"] == METER
][0]
uuid = mp["uuid"]
start = dt.datetime(2026, 11, 21, 20, 30, tzinfo=TZ)
now = dt.datetime.now(TZ)
rs = []
t = start
while t < now:
    e = min(t + dt.timedelta(days=3), now)
    rs += req(
        "GET",
        f"/meteringpoints/{uuid}/readings?from={int(t.timestamp() * 1000)}&to={int(e.timestamp() * 1000)}",
        tok=tok,
    )
    t = e
rs = sorted({r["readingTime"]: r for r in rs}.values(), key=lambda r: r["readingTime"])
json.dump(
    {"fetched_at": now.isoformat(), "meter": mp["sensorIdentifier"], "readings": rs},
    open(sys.argv[1], "w"),
)
print("fetched", len(rs), "readings", "until", now.strftime("%d.%m %H:%M"))
