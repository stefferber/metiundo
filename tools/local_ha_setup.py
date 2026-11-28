"""Onboard the throwaway local HA instance and add the metiundo integration via REST."""

import json
import os
import pathlib
import secrets
import urllib.parse
import urllib.request

HA = "http://127.0.0.1:8123"
ROOT = pathlib.Path(__file__).resolve().parent.parent
CID = HA + "/"
env = dict(
    l.split("=", 1) for l in (ROOT / ".env").read_text().splitlines() if "=" in l
)


def call(method, path, body=None, token=None, form=False):
    data = None
    headers = {}
    if body is not None:
        if form:
            data = urllib.parse.urlencode(body).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(HA + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {path}: HTTP {e.code} {e.read()[:300]!r}")


login_file = ROOT / os.environ.get("HA_CONFIG", "ha_config") / ".local_ha_login.json"
if not login_file.exists():
    pw = secrets.token_urlsafe(12)
    res = call(
        "POST",
        "/api/onboarding/users",
        {
            "client_id": CID,
            "name": "Local Test",
            "username": "test",
            "password": pw,
            "language": "en",
        },
    )
    tok = call(
        "POST",
        "/auth/token",
        {
            "grant_type": "authorization_code",
            "code": res["auth_code"],
            "client_id": CID,
        },
        form=True,
    )
    login_file.write_text(
        json.dumps(
            {"username": "test", "password": pw, "refresh_token": tok["refresh_token"]}
        )
    )
    login_file.chmod(0o600)
    access = tok["access_token"]
    call("POST", "/api/onboarding/core_config", {}, access)
    call("POST", "/api/onboarding/analytics", {}, access)
    call(
        "POST",
        "/api/onboarding/integration",
        {"client_id": CID, "redirect_uri": CID + "?auth_callback=1"},
        access,
    )
else:
    rt = json.loads(login_file.read_text())["refresh_token"]
    access = call(
        "POST",
        "/auth/token",
        {"grant_type": "refresh_token", "refresh_token": rt, "client_id": CID},
        form=True,
    )["access_token"]

(ROOT / os.environ.get("HA_CONFIG", "ha_config") / ".access_token").write_text(access)
entries = call("GET", "/api/config/config_entries/entry?domain=metiundo", token=access)
if entries:
    print(
        "metiundo already configured:", [(e["entry_id"], e["state"]) for e in entries]
    )
    raise SystemExit
flow = call(
    "POST",
    "/api/config/config_entries/flow",
    {"handler": "metiundo", "show_advanced_options": False},
    access,
)
print("step:", flow.get("step_id"))
flow = call(
    "POST",
    f"/api/config/config_entries/flow/{flow['flow_id']}",
    {"email": env["METIUNDO_USERNAME"], "password": env["METIUNDO_PASSWORD"]},
    access,
)
print(
    "step:",
    flow.get("step_id"),
    flow.get("errors"),
    flow.get("description_placeholders"),
)
flow = call(
    "POST",
    f"/api/config/config_entries/flow/{flow['flow_id']}",
    {"history_start": "2026-11-22"},
    access,
)
print(
    "result:",
    flow.get("type"),
    flow.get("title"),
    (flow.get("result") or {}).get("state"),
)
