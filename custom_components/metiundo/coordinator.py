"""Data update coordinator for metiundo."""

from __future__ import annotations

import logging
from datetime import date, datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    MeteringPoint,
    MetiundoAuthError,
    MetiundoClient,
    MetiundoError,
)
from .const import CONF_HISTORY_START, DOMAIN, ELECTRICITY_METER_TYPES, UPDATE_INTERVAL
from .statistics import async_import_meter_statistics

_LOGGER = logging.getLogger(__name__)

type MetiundoConfigEntry = ConfigEntry[MetiundoCoordinator]


class MetiundoCoordinator(DataUpdateCoordinator[dict[str, MeteringPoint]]):
    """Polls the latest readings of all accessible meters every 15 minutes."""

    config_entry: MetiundoConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: MetiundoConfigEntry,
        client: MetiundoClient,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client
        self._known_meters: set[str] | None = None

    @property
    def history_start(self) -> datetime:
        """Local midnight of the configured history start date."""
        raw = self.config_entry.data.get(CONF_HISTORY_START)
        start_date = date.fromisoformat(raw) if raw else dt_util.now().date()
        return dt_util.start_of_local_day(start_date)

    async def _async_update_data(self) -> dict[str, MeteringPoint]:
        try:
            meters = await self.client.get_metering_points()
        except MetiundoAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except MetiundoError as err:
            raise UpdateFailed(str(err)) from err

        # A meter may be visible to several configured metiundo accounts;
        # the account that was added first handles it.
        claimed = {
            uuid
            for entry in self.hass.config_entries.async_loaded_entries(DOMAIN)
            if entry.entry_id != self.config_entry.entry_id
            and entry.created_at < self.config_entry.created_at
            and isinstance(getattr(entry, "runtime_data", None), MetiundoCoordinator)
            and entry.runtime_data.data
            for uuid in entry.runtime_data.data
        }
        data = {
            m.uuid: m
            for m in meters
            if m.meter_type in ELECTRICITY_METER_TYPES and m.uuid not in claimed
        }

        if self._known_meters is None:
            self._known_meters = set(data)
        elif set(data) != self._known_meters:
            _LOGGER.info("Accessible metiundo meters changed, reloading integration")
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)

        for meter in data.values():
            try:
                await async_import_meter_statistics(
                    self.hass, self.client, meter, self.history_start
                )
            except MetiundoAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except MetiundoError as err:
                # Statistics will catch up on the next poll.
                _LOGGER.warning(
                    "Could not import statistics for meter %s: %s",
                    meter.display_id,
                    err,
                )
        return data
