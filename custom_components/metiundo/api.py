"""Minimal async client for the metiundo readings API.

API docs: https://api.metiundo.de/docs/
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

import aiohttp

from .const import API_BASE_URL

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=60)


class MetiundoError(Exception):
    """Base error for the metiundo API."""


class MetiundoAuthError(MetiundoError):
    """Invalid credentials or the session could not be renewed."""


class MetiundoConnectionError(MetiundoError):
    """The API could not be reached or returned an unexpected response."""


class MetiundoRateLimitError(MetiundoConnectionError):
    """The API rate limit was exceeded (HTTP 429)."""


@dataclass(slots=True)
class Reading:
    """One meter reading. Energy values are in mWh."""

    reading_time: int  # epoch milliseconds
    energy_out: int | None  # consumption register 1.8.0
    energy_in: int | None  # production register 2.8.0
    status: str | None = None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Reading:
        """Build a reading from an API payload."""
        return cls(
            reading_time=int(data["readingTime"]),
            energy_out=data.get("energyOut"),
            energy_in=data.get("energyIn"),
            status=data.get("receivedStatus"),
        )


@dataclass(slots=True)
class MeteringPoint:
    """A metering point the account has access to."""

    uuid: str
    name: str
    meter_type: str
    sensor_identifier: str | None
    description: str | None
    available_fields: list[str] = field(default_factory=list)
    first_reading: Reading | None = None
    last_reading: Reading | None = None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> MeteringPoint:
        """Build a metering point from an API payload."""
        first = data.get("firstReading")
        last = data.get("lastReading")
        return cls(
            uuid=data["uuid"],
            name=data.get("name") or data.get("sensorIdentifier") or data["uuid"],
            meter_type=data.get("meterType", ""),
            sensor_identifier=data.get("sensorIdentifier"),
            description=data.get("description"),
            available_fields=list(data.get("availableFields") or []),
            first_reading=Reading.from_api(first) if first else None,
            last_reading=Reading.from_api(last) if last else None,
        )

    @property
    def display_id(self) -> str:
        """Human readable meter number (falls back to UUID)."""
        return (self.sensor_identifier or self.uuid).upper()


class MetiundoClient:
    """Async client handling login, token refresh and data requests."""

    def __init__(
        self, session: aiohttp.ClientSession, email: str, password: str
    ) -> None:
        """Initialize the client."""
        self._session = session
        self._email = email
        self._password = password
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._auth_lock = asyncio.Lock()

    async def login(self) -> None:
        """Log in with email and password."""
        data = await self._raw_request(
            "POST",
            "/auth/login",
            json={"email": self._email, "password": self._password},
            authenticated=False,
        )
        try:
            tokens = data["tokens"]
            self._access_token = tokens["accessToken"]
            self._refresh_token = tokens.get("refreshToken")
        except (KeyError, TypeError) as err:
            raise MetiundoConnectionError("Unexpected login response") from err

    async def _renew(self, failed_token: str | None) -> None:
        """Renew the access token (refresh token first, then full login)."""
        async with self._auth_lock:
            if self._access_token is not None and self._access_token != failed_token:
                return  # another request already renewed the token
            if self._refresh_token:
                try:
                    data = await self._raw_request(
                        "POST",
                        "/auth/refresh",
                        json={"refreshToken": self._refresh_token},
                        authenticated=False,
                    )
                    self._access_token = data["accessToken"]
                    self._refresh_token = data.get("refreshToken")
                    return
                except (MetiundoAuthError, KeyError, TypeError):
                    _LOGGER.debug("Token refresh failed, logging in again")
            self._refresh_token = None
            await self.login()

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Perform an authenticated request, renewing the token once on 401."""
        if self._access_token is None:
            await self._renew(None)
        token = self._access_token
        try:
            return await self._raw_request(method, path, **kwargs)
        except MetiundoAuthError:
            await self._renew(token)
            return await self._raw_request(method, path, **kwargs)

    async def _raw_request(
        self,
        method: str,
        path: str,
        *,
        authenticated: bool = True,
        **kwargs: Any,
    ) -> Any:
        headers = {"Accept": "application/json"}
        if authenticated and self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        try:
            async with self._session.request(
                method,
                f"{API_BASE_URL}{path}",
                headers=headers,
                timeout=REQUEST_TIMEOUT,
                **kwargs,
            ) as resp:
                if resp.status == 401:
                    raise MetiundoAuthError("Authentication failed")
                if resp.status == 429:
                    raise MetiundoRateLimitError("Rate limit exceeded")
                if resp.status >= 400:
                    text = await resp.text()
                    raise MetiundoConnectionError(
                        f"{method} {path} failed with HTTP {resp.status}: {text[:200]}"
                    )
                return await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise MetiundoConnectionError(f"Error talking to metiundo: {err}") from err

    async def get_metering_points(self) -> list[MeteringPoint]:
        """Return all metering points accessible to the user (incl. last reading)."""
        data = await self._request("GET", "/meteringpoints")
        return [MeteringPoint.from_api(item) for item in data or []]

    async def get_readings(
        self, uuid: str, start_ms: int, end_ms: int
    ) -> list[Reading]:
        """Return readings in [start_ms, end_ms), sorted ascending by time."""
        data = await self._request(
            "GET",
            f"/meteringpoints/{uuid}/readings",
            params={"from": start_ms, "to": end_ms},
        )
        readings = [Reading.from_api(item) for item in data or []]
        readings.sort(key=lambda r: r.reading_time)
        return readings
