"""Tests for graceful decoding of known and unknown enum register values."""

from typing import Any

from modbus_connection.model import RegisterField
import pytest

from weishaupt_modbus_client import (
    HeatPumpConfig,
    HeatPumpFault,
    HeatPumpInput,
    SecondHeatSourceConfig,
    SysError,
    SysErrorFree,
    SystemStatus,
    Weishaupt,
)
from weishaupt_modbus_client.model import SysErrorFree as ModelSysErrorFree

from .fake_unit import FakeModbusUnit


class StaticUnit(FakeModbusUnit):
    """Synthetic Modbus unit returning configured register values."""

    def __init__(self, registers: dict[int, int]) -> None:
        """Initialize the register map."""
        super().__init__()
        self.registers = registers

    async def read_holding_registers(self, address: int, count: int) -> list[int]:
        """Return configured holding-register values."""
        return [
            self.registers.get(register, 0)
            for register in range(address, address + count)
        ]

    async def read_input_registers(self, address: int, count: int) -> list[int]:
        """Return configured input-register values."""
        return [
            self.registers.get(register, 0)
            for register in range(address, address + count)
        ]


def test_syserror_no_error_decodes_from_65535() -> None:
    """Unsigned sentinel 65535 decodes as SysError.NO_ERROR on error and warning."""
    assert SystemStatus.error.decode([65535]) is SysError.NO_ERROR
    assert SystemStatus.warning.decode([65535]) is SysError.NO_ERROR


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param(0, SysErrorFree.FAULT, id="fault"),
        pytest.param(1, SysErrorFree.ERROR_FREE, id="error_free"),
        pytest.param(9999, None, id="unknown"),
    ],
)
def test_sys_error_free_decoding(raw: int, expected: SysErrorFree | None) -> None:
    """SystemStatus.error_free decodes 0/1 to SysErrorFree and unknown codes to None."""
    assert SysErrorFree is ModelSysErrorFree
    assert SystemStatus.error_free.decode([raw]) is expected


@pytest.mark.parametrize(
    "field",
    [
        pytest.param(SystemStatus.error, id="system_error"),
        pytest.param(SystemStatus.warning, id="system_warning"),
        pytest.param(SystemStatus.operating_display, id="system_operating_display"),
        pytest.param(HeatPumpInput.operation, id="heat_pump_operation"),
        pytest.param(HeatPumpConfig.configuration, id="heat_pump_configuration"),
        pytest.param(
            SecondHeatSourceConfig.configuration,
            id="second_heat_source_configuration",
        ),
    ],
)
def test_unknown_enum_raw_value_decodes_as_none(field: RegisterField[Any]) -> None:
    """Unrecognized firmware enum codes decode to None instead of raising."""
    assert field.decode([9999]) is None


async def test_unknown_enum_value_preserves_sibling_system_fields() -> None:
    """An unknown enum code does not break polling of sibling SystemStatus fields."""
    device = Weishaupt(
        StaticUnit(
            {
                SystemStatus.outside_temperature.address: 125,
                SystemStatus.intake_temperature.address: 110,
                SystemStatus.error.address: 9999,
                SystemStatus.warning.address: 65535,
                SystemStatus.error_free.address: 1,
                SystemStatus.operating_display.address: 9999,
            }
        ),
        ("system",),
    )

    report = await device.async_update()

    assert "system_input" in report.updated
    assert not report.failed
    assert device.system_input.outside_temperature == 12.5
    assert device.system_input.intake_temperature == 11.0
    assert device.system_input.error is None
    assert device.system_input.warning is SysError.NO_ERROR
    assert device.system_input.error_free is SysErrorFree.ERROR_FREE
    assert int(device.system_input.error_free) == 1
    assert device.system_input.operating_display is None


async def test_unknown_enum_value_preserves_sibling_heat_pump_fields() -> None:
    """An unknown enum code does not break polling of sibling HeatPumpInput fields."""
    device = Weishaupt(
        StaticUnit(
            {
                HeatPumpInput.operation.address: 9999,
                HeatPumpInput.fault.address: HeatPumpFault.NO_FAULT,
                HeatPumpInput.power_request.address: 42,
                HeatPumpInput.flow_temperature.address: 350,
                HeatPumpInput.return_temperature.address: 300,
                HeatPumpInput.precise_flow_temperature.address: 352,
            }
        ),
        ("heat_pump",),
    )

    report = await device.async_update()

    assert "heat_pump_input" in report.updated
    assert not report.failed
    assert device.heat_pump_input.operation is None
    assert device.heat_pump_input.fault is HeatPumpFault.NO_FAULT
    assert device.heat_pump_input.power_request == 42
    assert device.heat_pump_input.flow_temperature == 35.0
    assert device.heat_pump_input.return_temperature == 30.0
    assert device.heat_pump_input.temperature_spread == 5.2
