"""Sensors for metiundo meters.

The energy sensors show the latest meter reading only and deliberately have no
state_class: metiundo delivers readings 1-6 hours late, so statistics compiled by
the recorder from these states would book energy into the wrong hours. Long-term
statistics with full history are imported separately (see statistics.py) as
``metiundo:<meter>_consumption`` / ``_production`` for the Energy dashboard.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import EntityCategory, UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .api import MeteringPoint
from .const import (
    DOMAIN,
    FIELD_CONSUMPTION,
    FIELD_PRODUCTION,
    MANUFACTURER,
    MWH_PER_KWH,
)
from .coordinator import MetiundoConfigEntry, MetiundoCoordinator

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class MetiundoSensorDescription(SensorEntityDescription):
    """Describes a metiundo sensor."""

    required_field: str | None
    value_fn: Callable[[MeteringPoint], float | datetime | None]


def _energy(meter: MeteringPoint, field: str) -> float | None:
    reading = meter.last_reading
    if reading is None:
        return None
    value = reading.energy_out if field == FIELD_CONSUMPTION else reading.energy_in
    return None if value is None else value / MWH_PER_KWH


def _reading_time(meter: MeteringPoint) -> datetime | None:
    if meter.last_reading is None:
        return None
    return dt_util.utc_from_timestamp(meter.last_reading.reading_time / 1000)


SENSORS: tuple[MetiundoSensorDescription, ...] = (
    MetiundoSensorDescription(
        key="consumption",
        translation_key="consumption",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        required_field=FIELD_CONSUMPTION,
        value_fn=lambda m: _energy(m, FIELD_CONSUMPTION),
    ),
    MetiundoSensorDescription(
        key="production",
        translation_key="production",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        required_field=FIELD_PRODUCTION,
        value_fn=lambda m: _energy(m, FIELD_PRODUCTION),
    ),
    MetiundoSensorDescription(
        key="last_reading",
        translation_key="last_reading",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        required_field=None,
        value_fn=_reading_time,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MetiundoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up metiundo sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        MetiundoSensor(coordinator, uuid, description)
        for uuid, meter in coordinator.data.items()
        for description in SENSORS
        if description.required_field is None
        or description.required_field in meter.available_fields
    )


class MetiundoSensor(CoordinatorEntity[MetiundoCoordinator], SensorEntity):
    """A metiundo meter sensor."""

    _attr_has_entity_name = True
    entity_description: MetiundoSensorDescription

    def __init__(
        self,
        coordinator: MetiundoCoordinator,
        uuid: str,
        description: MetiundoSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._uuid = uuid
        meter = coordinator.data[uuid]
        self._attr_unique_id = f"{uuid}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, uuid)},
            name=f"{meter.name} ({meter.display_id})",
            manufacturer=MANUFACTURER,
            model=meter.meter_type,
            serial_number=meter.sensor_identifier,
        )

    @property
    def available(self) -> bool:
        """Return if the meter is still accessible."""
        return super().available and self._uuid in self.coordinator.data

    @property
    def native_value(self) -> float | datetime | None:
        """Return the sensor value."""
        meter = self.coordinator.data.get(self._uuid)
        return None if meter is None else self.entity_description.value_fn(meter)
