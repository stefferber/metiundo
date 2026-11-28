"""Import metiundo meter readings as long-term (external) statistics.

The metiundo API delivers 15-minute meter readings with a delay of roughly
20 minutes. A plain sensor would attribute that energy to the hour in which it
was *fetched*. Importing external statistics instead places every kWh into the
hour it was actually measured, and lets us backfill history from a chosen start
date. These statistics can be selected directly in the Energy dashboard.
"""

from __future__ import annotations

import logging
import re
from bisect import bisect_right
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticData, StatisticMetaData
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .api import MeteringPoint, MetiundoClient, Reading
from .const import (
    DOMAIN,
    FIELD_CONSUMPTION,
    FIELD_PRODUCTION,
    MWH_PER_KWH,
    READINGS_CHUNK,
)

_LOGGER = logging.getLogger(__name__)

HOUR = timedelta(hours=1)

# (API field, statistic id suffix, human readable label)
REGISTERS: tuple[tuple[str, str, str], ...] = (
    (FIELD_CONSUMPTION, "consumption", "consumption (1.8.0)"),
    (FIELD_PRODUCTION, "production", "production (2.8.0)"),
)


def statistic_id(meter: MeteringPoint, suffix: str) -> str:
    """Return the external statistic id for a meter register."""
    slug = re.sub(r"[^a-z0-9_]", "_", meter.display_id.lower())
    return f"{DOMAIN}:{slug}_{suffix}"


def _metadata(meter: MeteringPoint, stat_id: str, label: str) -> StatisticMetaData:
    meta: dict[str, Any] = {
        "has_sum": True,
        "name": f"metiundo {meter.name} ({meter.display_id}) {label}",
        "source": DOMAIN,
        "statistic_id": stat_id,
        "unit_of_measurement": UnitOfEnergy.KILO_WATT_HOUR,
    }
    # Keys added in newer Home Assistant versions; only set them when supported.
    supported = getattr(StatisticMetaData, "__annotations__", {})
    if "has_mean" in supported:
        meta["has_mean"] = False
    if "mean_type" in supported:
        from homeassistant.components.recorder.models import (
            StatisticMeanType,
        )

        meta["mean_type"] = StatisticMeanType.NONE
    if "unit_class" in supported:
        meta["unit_class"] = "energy"
    return meta  # type: ignore[return-value]


def _value(reading: Reading, field: str) -> int | None:
    return reading.energy_out if field == FIELD_CONSUMPTION else reading.energy_in


def build_hourly_statistics(
    readings: list[Reading],
    field: str,
    begin: datetime,
    prev_state_mwh: int | None,
    prev_sum_kwh: float,
) -> list[StatisticData]:
    """Turn sorted 15-min readings into hourly statistics starting at ``begin``.

    The statistic row for hour [H, H+1h) carries the meter state at H+1h and the
    cumulative sum since the history start. ``prev_state_mwh`` is the meter state
    at ``begin``; if ``None`` it is taken from the readings (initial backfill).
    """
    points = [
        (r.reading_time, v) for r in readings if (v := _value(r, field)) is not None
    ]
    if not points:
        return []
    times = [t for t, _ in points]

    def state_at(moment: datetime) -> int | None:
        """Latest reading at or before ``moment``."""
        idx = bisect_right(times, int(moment.timestamp() * 1000))
        return points[idx - 1][1] if idx else None

    if prev_state_mwh is None:
        prev_state_mwh = state_at(begin)
        if prev_state_mwh is None:
            # No reading at/before the start: begin at the first available reading.
            first = dt_util.utc_from_timestamp(times[0] / 1000)
            begin = first.replace(minute=0, second=0, microsecond=0)
            if first > begin:
                begin += HOUR
            prev_state_mwh = state_at(begin)
            if prev_state_mwh is None:
                return []

    last_time = dt_util.utc_from_timestamp(times[-1] / 1000)
    stats: list[StatisticData] = []
    total = prev_sum_kwh
    hour = begin
    while hour + HOUR <= last_time:
        end_state = state_at(hour + HOUR)
        if end_state is None:
            hour += HOUR
            continue
        if end_state < prev_state_mwh:
            # Registers never decrease; treat as a glitch and keep the last state.
            _LOGGER.debug(
                "Ignoring decreasing %s reading at %s (%s < %s)",
                field,
                hour + HOUR,
                end_state,
                prev_state_mwh,
            )
            end_state = prev_state_mwh
        total += (end_state - prev_state_mwh) / MWH_PER_KWH
        prev_state_mwh = end_state
        stats.append(
            StatisticData(
                start=hour,
                state=end_state / MWH_PER_KWH,
                sum=round(total, 6),
            )
        )
        hour += HOUR
    return stats


async def _last_statistic(
    hass: HomeAssistant, stat_id: str
) -> tuple[datetime, float, int] | None:
    """Return (start of last hour, sum kWh, state mWh) of the last stored row."""
    result = await get_instance(hass).async_add_executor_job(
        get_last_statistics, hass, 1, stat_id, True, {"state", "sum"}
    )
    rows = result.get(stat_id)
    if not rows:
        return None
    row = rows[0]
    raw_start: Any = row["start"]  # float timestamp (older HA: datetime)
    start = (
        raw_start
        if isinstance(raw_start, datetime)
        else dt_util.utc_from_timestamp(raw_start)
    )
    return (
        start,
        float(row.get("sum") or 0.0),
        round(float(row.get("state") or 0.0) * MWH_PER_KWH),
    )


async def async_import_meter_statistics(
    hass: HomeAssistant,
    client: MetiundoClient,
    meter: MeteringPoint,
    history_start: datetime,
) -> None:
    """Fetch new readings for a meter and store them as hourly statistics."""
    registers = [r for r in REGISTERS if r[0] in meter.available_fields]
    if not registers:
        return

    history_start = dt_util.as_utc(history_start).replace(
        minute=0, second=0, microsecond=0
    )
    last: dict[str, tuple[datetime, float, int] | None] = {}
    for _field, suffix, _label in registers:
        last[suffix] = await _last_statistic(hass, statistic_id(meter, suffix))

    begins = {
        suffix: (row[0] + HOUR if row else history_start)
        for suffix, row in last.items()
    }
    fetch_from = min(begins.values())
    now = dt_util.utcnow()
    if fetch_from + HOUR > now:
        return

    readings: list[Reading] = []
    chunk_start = fetch_from
    while chunk_start < now:
        chunk_end = min(chunk_start + READINGS_CHUNK, now)
        readings.extend(
            await client.get_readings(
                meter.uuid,
                int(chunk_start.timestamp() * 1000),
                # "to" is exclusive; +1 ms keeps a reading exactly at chunk_end.
                int(chunk_end.timestamp() * 1000) + 1,
            )
        )
        chunk_start = chunk_end
    # Drop duplicates at chunk borders.
    readings = list({r.reading_time: r for r in readings}.values())
    readings.sort(key=lambda r: r.reading_time)

    for field, suffix, label in registers:
        row = last[suffix]
        stats = build_hourly_statistics(
            readings,
            field,
            begins[suffix],
            row[2] if row else None,
            row[1] if row else 0.0,
        )
        if not stats:
            continue
        stat_id = statistic_id(meter, suffix)
        _LOGGER.debug(
            "Importing %s hourly statistics for %s (%s .. %s)",
            len(stats),
            stat_id,
            stats[0]["start"],
            stats[-1]["start"],
        )
        async_add_external_statistics(hass, _metadata(meter, stat_id, label), stats)
