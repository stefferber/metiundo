"""Tests for converting 15-minute readings into hourly statistics."""

from datetime import UTC, datetime, timedelta

from custom_components.metiundo.api import Reading
from custom_components.metiundo.const import FIELD_CONSUMPTION, FIELD_PRODUCTION
from custom_components.metiundo.statistics import build_hourly_statistics

T0 = datetime(2026, 11, 21, 23, 0, tzinfo=UTC)  # 22.11.2026 00:00 CET


def _readings(values: list[int], start: datetime = T0) -> list[Reading]:
    """One reading every 15 minutes; consumption = value, production = value // 10."""
    return [
        Reading(
            reading_time=int((start + timedelta(minutes=15 * i)).timestamp() * 1000),
            energy_out=v,
            energy_in=v // 10,
        )
        for i, v in enumerate(values)
    ]


def test_initial_backfill_uses_reading_at_start_as_baseline() -> None:
    # 2 full hours: +1 kWh in the first hour, +2 kWh in the second (values in mWh).
    vals = [
        10_000_000,
        10_250_000,
        10_500_000,
        10_750_000,
        11_000_000,
        11_500_000,
        12_000_000,
        12_500_000,
        13_000_000,
    ]
    stats = build_hourly_statistics(_readings(vals), FIELD_CONSUMPTION, T0, None, 0.0)
    assert [s["start"] for s in stats] == [T0, T0 + timedelta(hours=1)]
    assert [s["state"] for s in stats] == [11.0, 13.0]
    assert [s["sum"] for s in stats] == [1.0, 3.0]


def test_incomplete_hour_is_not_written() -> None:
    vals = [0, 1_000, 2_000, 3_000, 4_000, 5_000]  # 1h15m of data
    stats = build_hourly_statistics(_readings(vals), FIELD_CONSUMPTION, T0, None, 0.0)
    assert len(stats) == 1


def test_continuation_from_previous_statistics() -> None:
    begin = T0 + timedelta(hours=1)
    vals = [20_000_000, 20_500_000, 21_000_000, 21_500_000, 22_000_000]
    stats = build_hourly_statistics(
        _readings(vals, begin), FIELD_CONSUMPTION, begin, 20_000_000, 5.0
    )
    assert len(stats) == 1
    assert stats[0]["start"] == begin
    assert stats[0]["sum"] == 7.0
    assert stats[0]["state"] == 22.0


def test_decreasing_reading_is_ignored() -> None:
    vals = [5_000_000] * 4 + [0] + [5_000_000] * 3 + [6_000_000]
    stats = build_hourly_statistics(_readings(vals), FIELD_CONSUMPTION, T0, None, 0.0)
    assert [s["sum"] for s in stats] == [0.0, 1.0]
    assert stats[0]["state"] == 5.0


def test_gap_uses_latest_reading_before_hour_end() -> None:
    readings = _readings(
        [
            0,
            1_000_000,
            2_000_000,
            3_000_000,
            4_000_000,
            5_000_000,
            6_000_000,
            7_000_000,
            8_000_000,
        ]
    )
    del readings[4]  # missing reading exactly at T0 + 1h
    stats = build_hourly_statistics(readings, FIELD_CONSUMPTION, T0, None, 0.0)
    assert [s["sum"] for s in stats] == [3.0, 8.0]


def test_production_register() -> None:
    vals = [0, 1_000_000, 2_000_000, 3_000_000, 40_000_000]
    stats = build_hourly_statistics(_readings(vals), FIELD_PRODUCTION, T0, None, 0.0)
    assert stats[0]["sum"] == 4.0


def test_no_reading_at_start_begins_at_first_full_hour() -> None:
    start = T0 + timedelta(minutes=30)
    vals = [0, 1_000_000, 2_000_000, 3_000_000, 4_000_000, 5_000_000, 6_000_000]
    stats = build_hourly_statistics(
        _readings(vals, start), FIELD_CONSUMPTION, T0, None, 0.0
    )
    assert stats[0]["start"] == T0 + timedelta(hours=1)
    assert stats[0]["sum"] == 4.0
