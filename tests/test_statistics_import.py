"""Test importing readings into the recorder as external statistics."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components.recorder.statistics import get_last_statistics
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.metiundo.api import MeteringPoint, Reading
from custom_components.metiundo.statistics import async_import_meter_statistics

START = datetime(2026, 11, 21, 23, 0, tzinfo=UTC)
METER = MeteringPoint(
    uuid="uuid-1",
    name="Flat 1",
    meter_type="electricity",
    sensor_identifier="1ABC0000000001",
    description=None,
    available_fields=["energyOut", "energyIn"],
)


def _readings(start: datetime, count: int, base: int) -> list[Reading]:
    return [
        Reading(
            int((start + timedelta(minutes=15 * i)).timestamp() * 1000),
            base + i * 250_000,  # +1 kWh per hour
            0,
        )
        for i in range(count)
    ]


@pytest.fixture(autouse=True)
def auto_recorder(recorder_mock):
    """Run with a real recorder."""
    return


async def test_backfill_and_continue(hass: HomeAssistant) -> None:
    client = AsyncMock()
    client.get_readings.return_value = _readings(START, 13, 10_000_000)  # 3 hours

    with patch(
        "custom_components.metiundo.statistics.dt_util.utcnow",
        return_value=START + timedelta(hours=3, minutes=5),
    ):
        await async_import_meter_statistics(hass, client, METER, START)
    await async_wait_recording_done(hass)

    stat_id = "metiundo:1abc0000000001_consumption"
    last = await hass.async_add_executor_job(
        get_last_statistics, hass, 1, stat_id, True, {"sum", "state"}
    )
    row = last[stat_id][0]
    assert row["sum"] == pytest.approx(3.0)
    assert row["state"] == pytest.approx(13.0)

    # Next poll: two more hours arrive, continuation must pick up the sum.
    client.get_readings.return_value = _readings(
        START + timedelta(hours=3), 9, 13_000_000
    )
    with patch(
        "custom_components.metiundo.statistics.dt_util.utcnow",
        return_value=START + timedelta(hours=5, minutes=5),
    ):
        await async_import_meter_statistics(hass, client, METER, START)
    await async_wait_recording_done(hass)

    from_ms = client.get_readings.call_args.args[1]
    assert from_ms == int((START + timedelta(hours=3)).timestamp() * 1000)
    last = await hass.async_add_executor_job(
        get_last_statistics, hass, 1, stat_id, True, {"sum", "state"}
    )
    row = last[stat_id][0]
    assert row["sum"] == pytest.approx(5.0)
    assert row["state"] == pytest.approx(15.0)
