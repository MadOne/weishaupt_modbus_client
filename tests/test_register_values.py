"""Regression tests for the Weishaupt input register formats."""

from modbus_connection.model import RegisterField
import pytest

from weishaupt_modbus_client import (
    DomesticHotWaterInput,
    HeatingCircuitInput,
    HeatPumpInput,
    SecondHeatSourceInput,
    StatisticsInput,
    SystemStatus,
)

ENERGY_FIELDS: tuple[RegisterField[int], ...] = (
    StatisticsInput.total_energy_today,
    StatisticsInput.total_energy_yesterday,
    StatisticsInput.total_energy_month,
    StatisticsInput.total_energy_year,
    StatisticsInput.heating_energy_today,
    StatisticsInput.heating_energy_yesterday,
    StatisticsInput.heating_energy_month,
    StatisticsInput.heating_energy_year,
    StatisticsInput.hot_water_energy_today,
    StatisticsInput.hot_water_energy_yesterday,
    StatisticsInput.hot_water_energy_month,
    StatisticsInput.hot_water_energy_year,
    StatisticsInput.cooling_energy_today,
    StatisticsInput.cooling_energy_yesterday,
    StatisticsInput.cooling_energy_month,
    StatisticsInput.cooling_energy_year,
    StatisticsInput.defrost_energy_today,
    StatisticsInput.defrost_energy_yesterday,
    StatisticsInput.defrost_energy_month,
    StatisticsInput.defrost_energy_year,
    StatisticsInput.total_energy_2_today,
    StatisticsInput.total_energy_2_yesterday,
    StatisticsInput.total_energy_2_month,
    StatisticsInput.total_energy_2_year,
    StatisticsInput.electric_energy_today,
    StatisticsInput.electric_energy_yesterday,
    StatisticsInput.electric_energy_month,
    StatisticsInput.electric_energy_year,
)

SWITCH_CYCLE_FIELDS: tuple[RegisterField[int], ...] = (
    SecondHeatSourceInput.electric_heater_1_switch_cycles,
    SecondHeatSourceInput.electric_heater_2_switch_cycles,
)

OPERATING_HOURS_FIELDS: tuple[RegisterField[int], ...] = (
    SecondHeatSourceInput.electric_heater_1_operating_hours,
    SecondHeatSourceInput.electric_heater_2_operating_hours,
)

UNSIGNED_COUNTER_FIELDS: tuple[RegisterField[int], ...] = (
    *ENERGY_FIELDS,
    *SWITCH_CYCLE_FIELDS,
    *OPERATING_HOURS_FIELDS,
    HeatPumpInput.power_consumption,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(0, 0), (55, 55), (100, 100), (101, None), (253, None), (65535, None)],
)
def test_percentage_registers(raw: int, expected: int | None) -> None:
    """Percent values can be valid, out of range or unavailable."""
    assert HeatPumpInput.power_request.decode([raw]) == expected
    assert HeatingCircuitInput.room_humidity.decode([raw]) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (0x8000, None),
        (0x8001, None),
        (0x8002, None),
        (0x800A, None),
        (0x800B, None),
        (65526, -1.0),
        (350, 35.0),
    ],
)
def test_actual_temperature_registers(raw: int, expected: float | None) -> None:
    """Fault and digital statuses are distinct from signed sensor readings."""
    fields = (
        SystemStatus.outside_temperature,
        SystemStatus.intake_temperature,
        HeatingCircuitInput.room_temperature,
        HeatingCircuitInput.flow_temperature,
        DomesticHotWaterInput.temperature,
        HeatPumpInput.flow_temperature,
        HeatPumpInput.return_temperature,
        HeatPumpInput.diverter_temperature,
        HeatPumpInput.precise_flow_temperature,
    )
    for field in fields:
        assert field.decode([raw]) == expected, field.address


@pytest.mark.parametrize("raw", [0, 32768, 40000, 65535])
def test_unsigned_counter_energy_and_power_registers(raw: int) -> None:
    """Unsigned counter, energy, and power registers decode as non-negative ints."""
    for field in UNSIGNED_COUNTER_FIELDS:
        decoded = field.decode([raw])
        assert type(decoded) is int, field.address
        assert decoded == raw, field.address


@pytest.mark.parametrize(
    ("fields", "expected_unit"),
    [
        pytest.param(ENERGY_FIELDS, "kWh", id="energy_kwh"),
        pytest.param(OPERATING_HOURS_FIELDS, "h", id="operating_hours"),
        pytest.param((HeatPumpInput.power_consumption,), "W", id="power_w"),
        pytest.param(SWITCH_CYCLE_FIELDS, None, id="switch_cycles_unitless"),
    ],
)
def test_unsigned_register_units(
    fields: tuple[RegisterField[int], ...], expected_unit: str | None
) -> None:
    """Unsigned counter, energy, and power registers expose expected unit metadata."""
    for field in fields:
        assert field.unit == expected_unit, field.address
