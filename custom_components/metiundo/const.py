"""Constants for the metiundo integration."""

from datetime import timedelta
from typing import Final

DOMAIN: Final = "metiundo"
MANUFACTURER: Final = "metiundo"

API_BASE_URL: Final = "https://api.metiundo.de/v1"

CONF_HISTORY_START: Final = "history_start"

# Metering data arrives in 15 minute intervals (with ~20 min delivery delay).
UPDATE_INTERVAL: Final = timedelta(minutes=15)

# Re-check which metering points the account can access.
METER_LIST_REFRESH: Final = timedelta(hours=6)

# Maximum time span requested per /readings call while backfilling history.
READINGS_CHUNK: Final = timedelta(days=7)

# Readings from the API are in milliwatt-hours.
MWH_PER_KWH: Final = 1_000_000

# Reading fields (registers) for electricity meters.
FIELD_CONSUMPTION: Final = "energyOut"  # OBIS 1.8.0
FIELD_PRODUCTION: Final = "energyIn"  # OBIS 2.8.0

ELECTRICITY_METER_TYPES: Final = ("electricity", "electricity_iot")
