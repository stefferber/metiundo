"""Config flow for metiundo."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

try:  # Home Assistant >= 2026.x validates with probatio (voluptuous-compatible)
    import probatio as vol
except ImportError:  # older Home Assistant versions
    import voluptuous as vol  # type: ignore[no-redef]
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    DateSelector,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.util import dt as dt_util

from .api import MeteringPoint, MetiundoAuthError, MetiundoClient, MetiundoError
from .const import CONF_HISTORY_START, DOMAIN, ELECTRICITY_METER_TYPES

_LOGGER = logging.getLogger(__name__)

CREDENTIALS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): TextSelector(
            TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
        ),
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.PASSWORD, autocomplete="current-password"
            )
        ),
    }
)


class MetiundoConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for metiundo."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._credentials: dict[str, Any] = {}
        self._meters: list[MeteringPoint] = []

    async def _validate(self, email: str, password: str) -> list[MeteringPoint]:
        client = MetiundoClient(async_get_clientsession(self.hass), email, password)
        await client.login()
        return await client.get_metering_points()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the metiundo account credentials."""
        errors: dict[str, str] = {}
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            await self.async_set_unique_id(email.lower())
            self._abort_if_unique_id_configured()
            try:
                meters = await self._validate(email, user_input[CONF_PASSWORD])
            except MetiundoAuthError:
                errors["base"] = "invalid_auth"
            except MetiundoError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during metiundo login")
                errors["base"] = "unknown"
            else:
                self._meters = [
                    m for m in meters if m.meter_type in ELECTRICITY_METER_TYPES
                ]
                if not self._meters:
                    return self.async_abort(reason="no_meters")
                self._credentials = {
                    CONF_EMAIL: email,
                    CONF_PASSWORD: user_input[CONF_PASSWORD],
                }
                return await self.async_step_history()

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                CREDENTIALS_SCHEMA, user_input
            ),
            errors=errors,
        )

    async def async_step_history(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask from which date on history should be imported."""
        if user_input is not None:
            return self.async_create_entry(
                title=self._credentials[CONF_EMAIL],
                data={
                    **self._credentials,
                    CONF_HISTORY_START: user_input[CONF_HISTORY_START],
                },
            )

        first_times = [
            m.first_reading.reading_time for m in self._meters if m.first_reading
        ]
        default: date = (
            dt_util.as_local(dt_util.utc_from_timestamp(min(first_times) / 1000)).date()
            + timedelta(days=1)
            if first_times
            else dt_util.now().date()
        )
        meter_list = "\n".join(f"- {m.name} ({m.display_id})" for m in self._meters)
        return self.async_show_form(
            step_id="history",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_HISTORY_START, default=default.isoformat()
                    ): DateSelector()
                }
            ),
            description_placeholders={"meters": meter_list},
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle re-authentication after the stored password stopped working."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new password."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._validate(entry.data[CONF_EMAIL], user_input[CONF_PASSWORD])
            except MetiundoAuthError:
                errors["base"] = "invalid_auth"
            except MetiundoError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during metiundo login")
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    )
                }
            ),
            description_placeholders={"email": entry.data[CONF_EMAIL]},
            errors=errors,
        )
