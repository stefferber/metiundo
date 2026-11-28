"""Tests for the metiundo config flow and setup."""

from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.metiundo.api import MeteringPoint, MetiundoAuthError, Reading
from custom_components.metiundo.const import CONF_HISTORY_START, DOMAIN

METER = MeteringPoint(
    uuid="00000000-0000-4000-8000-000000000001",
    name="Flat 1",
    meter_type="electricity",
    sensor_identifier="1ABC0000000001",
    description=None,
    available_fields=["energyOut", "energyIn"],
    first_reading=Reading(1795170600000, 0, 0),
    last_reading=Reading(1795798800000, 95483000, 2303000),
)

CLIENT = "custom_components.metiundo.api.MetiundoClient"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(recorder_mock, enable_custom_integrations):
    """Enable custom integrations."""
    return


async def test_user_flow_creates_entry(hass: HomeAssistant) -> None:
    with (
        patch(f"{CLIENT}.login"),
        patch(f"{CLIENT}.get_metering_points", return_value=[METER]),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_EMAIL: "me@example.com", CONF_PASSWORD: "pw"}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "history"

    with (
        patch(f"{CLIENT}.get_metering_points", return_value=[METER]),
        patch("custom_components.metiundo.coordinator.async_import_meter_statistics"),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HISTORY_START: "2026-11-22"}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_EMAIL: "me@example.com",
        CONF_PASSWORD: "pw",
        CONF_HISTORY_START: "2026-11-22",
    }
    assert result["result"].unique_id == "me@example.com"

    state = hass.states.get("sensor.flat_1_1abc0000000001_energy_consumption_1_8_0")
    assert state is not None
    assert float(state.state) == pytest.approx(95.483)
    assert state.attributes["unit_of_measurement"] == "kWh"
    state = hass.states.get("sensor.flat_1_1abc0000000001_energy_production_2_8_0")
    assert float(state.state) == pytest.approx(2.303)


async def test_user_flow_invalid_auth(hass: HomeAssistant) -> None:
    with patch(f"{CLIENT}.login", side_effect=MetiundoAuthError):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_EMAIL: "me@example.com", CONF_PASSWORD: "bad"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_energy_sensors_have_no_state_class(hass: HomeAssistant) -> None:
    """Live sensors must not feed recorder statistics (data arrives hours late)."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="me@example.com",
        data={
            CONF_EMAIL: "me@example.com",
            CONF_PASSWORD: "pw",
            CONF_HISTORY_START: "2026-11-22",
        },
    )
    entry.add_to_hass(hass)
    with (
        patch(f"{CLIENT}.get_metering_points", return_value=[METER]),
        patch("custom_components.metiundo.coordinator.async_import_meter_statistics"),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    state = hass.states.get("sensor.flat_1_1abc0000000001_energy_consumption_1_8_0")
    assert state is not None
    assert "state_class" not in state.attributes


async def test_meter_shared_by_two_accounts_is_handled_once(
    hass: HomeAssistant,
) -> None:
    """A meter visible to two accounts is only handled by the account added first."""
    entries = []
    with (
        patch(f"{CLIENT}.get_metering_points", return_value=[METER]),
        patch(
            "custom_components.metiundo.coordinator.async_import_meter_statistics"
        ) as imp,
    ):
        for email in ("a@example.com", "b@example.com"):
            entry = MockConfigEntry(
                domain=DOMAIN,
                unique_id=email,
                data={
                    CONF_EMAIL: email,
                    CONF_PASSWORD: "pw",
                    CONF_HISTORY_START: "2026-11-22",
                },
            )
            entry.add_to_hass(hass)
            entries.append(entry)
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()
    assert set(entries[0].runtime_data.data) == {METER.uuid}
    assert entries[1].runtime_data.data == {}
    assert imp.call_count == 1
    assert len(hass.states.async_entity_ids("sensor")) == 3
