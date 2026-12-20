"""Tests for encoding and writing writable Weishaupt holding registers."""

from typing import Any

from modbus_connection.model import RegisterField
import pytest

from weishaupt_modbus_client import (
    DomesticHotWaterConfig,
    DomesticHotWaterConfiguration,
    ElectricHeater1Configuration,
    HeatingCircuitConfig,
    HeatingCircuitOperation,
    HeatPumpConfig,
    IOConfig,
    SecondHeatSourceConfig,
    SysOperatingMode,
    SystemConfig,
    Weishaupt,
    WsbPumpSettings,
)

from .fake_unit import FakeModbusUnit


class WriteRecordingUnit(FakeModbusUnit):
    """Synthetic Modbus unit recording register writes."""

    def __init__(self) -> None:
        """Initialize the write traces."""
        super().__init__()
        self.writes: list[tuple[int, int]] = []
        self.multi_writes: list[tuple[int, list[int]]] = []

    async def write_register(self, address: int, value: int) -> None:
        """Record a single holding-register write."""
        self.writes.append((address, value))

    async def write_registers(self, address: int, values: list[int]) -> None:
        """Record a multi-register holding write."""
        self.multi_writes.append((address, list(values)))


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        pytest.param(
            SystemConfig.operating_mode,
            SysOperatingMode.SUMMER,
            [3],
            id="system_operating_mode",
        ),
        pytest.param(
            HeatingCircuitConfig.operation_mode,
            HeatingCircuitOperation.COMFORT,
            [1],
            id="heating_circuit_operation_mode",
        ),
        pytest.param(
            DomesticHotWaterConfig.configuration,
            DomesticHotWaterConfiguration.PUMP,
            [2],
            id="dhw_configuration",
        ),
        pytest.param(
            SecondHeatSourceConfig.electric_heater_1_configuration,
            ElectricHeater1Configuration.ENABLED,
            [5],
            id="electric_heater_1_enabled",
        ),
        pytest.param(
            SecondHeatSourceConfig.electric_heater_1_configuration,
            ElectricHeater1Configuration.OFF,
            [255],
            id="electric_heater_1_off",
        ),
        pytest.param(
            DomesticHotWaterConfig.normal_temperature,
            48.5,
            [485],
            id="dhw_normal_temperature",
        ),
        pytest.param(
            HeatingCircuitConfig.heating_curve,
            0.75,
            [75],
            id="heating_circuit_heating_curve",
        ),
        pytest.param(
            HeatPumpConfig.heating_flow_rate_setpoint,
            1.25,
            [125],
            id="heat_pump_flow_rate_setpoint",
        ),
        pytest.param(
            SecondHeatSourceConfig.bivalence_temperature,
            -5.0,
            [65486],
            id="bivalence_temperature_negative",
        ),
        pytest.param(
            SecondHeatSourceConfig.limit_temperature,
            -10.5,
            [65431],
            id="limit_temperature_negative",
        ),
        pytest.param(
            SystemConfig.pv_setpoint,
            3500,
            [3500],
            id="pv_setpoint_3500",
        ),
        pytest.param(
            SystemConfig.pv_setpoint,
            40000,
            [40000],
            id="pv_setpoint_40000",
        ),
        pytest.param(
            IOConfig.sg_ready_1,
            1,
            [1],
            id="io_sg_ready_1",
        ),
    ],
)
def test_writable_register_field_encode(
    field: RegisterField[Any],
    value: Any,
    expected: list[int],
) -> None:
    """Writable register fields encode enums, scaled floats, negatives, and uints."""
    assert field.encode(value) == expected


@pytest.mark.parametrize(
    ("component_attr", "field_name", "value", "expected_write"),
    [
        pytest.param(
            "system_config",
            "operating_mode",
            SysOperatingMode.SUMMER,
            (40001, 3),
            id="system_operating_mode",
        ),
        pytest.param(
            "system_config",
            "pv_setpoint",
            40000,
            (40002, 40000),
            id="system_pv_setpoint",
        ),
        pytest.param(
            "heating_circuit_config",
            "operation_mode",
            HeatingCircuitOperation.COMFORT,
            (41103, 1),
            id="hc1_operation_mode",
        ),
        pytest.param(
            "heating_circuit_config",
            "heating_curve",
            0.75,
            (41108, 75),
            id="hc1_heating_curve",
        ),
        pytest.param(
            "heating_circuit5_config",
            "normal_room_target_temperature",
            21.5,
            (41506, 215),
            id="hc5_strided_normal_room_target_temperature",
        ),
        pytest.param(
            "domestic_hot_water_config",
            "configuration",
            DomesticHotWaterConfiguration.PUMP,
            (42101, 2),
            id="dhw_configuration",
        ),
        pytest.param(
            "domestic_hot_water_config",
            "normal_temperature",
            48.5,
            (42103, 485),
            id="dhw_normal_temperature",
        ),
        pytest.param(
            "heat_pump_config",
            "heating_flow_rate_setpoint",
            1.25,
            (43108, 125),
            id="hp_heating_flow_rate_setpoint",
        ),
        pytest.param(
            "second_heat_source_config",
            "electric_heater_1_configuration",
            ElectricHeater1Configuration.OFF,
            (44102, 255),
            id="second_heat_source_electric_heater_1_off",
        ),
        pytest.param(
            "second_heat_source_config",
            "limit_temperature",
            -10.5,
            (44104, 65431),
            id="second_heat_source_limit_temperature_negative",
        ),
        pytest.param(
            "second_heat_source_config",
            "bivalence_temperature",
            -5.0,
            (44105, 65486),
            id="second_heat_source_bivalence_temperature_negative",
        ),
        pytest.param(
            "io_config",
            "sg_ready_1",
            1,
            (45101, 1),
            id="io_sg_ready_1",
        ),
    ],
)
async def test_component_write_sends_encoded_value_to_resolved_address(
    component_attr: str,
    field_name: str,
    value: Any,
    expected_write: tuple[int, int],
) -> None:
    """Component.write encodes values and targets resolved (including strided) addresses."""
    unit = WriteRecordingUnit()
    device = Weishaupt(
        unit,
        (
            "system",
            "heating_circuit",
            "heating_circuit5",
            "domestic_hot_water",
            "heat_pump",
            "second_heat_source",
            "io",
        ),
    )

    component = getattr(device, component_attr)
    await component.write(field_name, value)

    assert unit.writes == [expected_write]
    assert unit.multi_writes == []


def test_holding_config_components_declare_holding_register_space() -> None:
    """Every config component explicitly declares register_space = 'holding'."""
    config_classes = (
        SystemConfig,
        HeatingCircuitConfig,
        DomesticHotWaterConfig,
        HeatPumpConfig,
        WsbPumpSettings,
        SecondHeatSourceConfig,
        IOConfig,
    )
    for cls in config_classes:
        assert cls.__dict__.get("register_space") == "holding", cls.__name__
