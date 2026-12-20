"""Tests for subsystem exports, deduplication, and component/field introspection."""

from modbus_connection.exceptions import ModbusExceptionError
import pytest

from weishaupt_modbus_client import (
    SUBSYSTEMS,
    DomesticHotWaterInput,
    HeatPumpConfig,
    HeatPumpInput,
    PumpLayout,
    SystemStatus,
    Weishaupt,
    WsbPumpSettings,
)
from weishaupt_modbus_client.model import SUBSYSTEMS as MODEL_SUBSYSTEMS

from .fake_unit import FakeModbusUnit


class InspectableUnit(FakeModbusUnit):
    """Synthetic Modbus unit with request recording and optional address rejection."""

    def __init__(self, rejected_addresses: set[int] | None = None) -> None:
        """Initialize the request log and rejected-address set."""
        super().__init__()
        self.rejected_addresses = rejected_addresses or set()
        self.requests: list[tuple[str, int, int]] = []

    async def read_holding_registers(self, address: int, count: int) -> list[int]:
        """Record and serve or reject a holding-register read."""
        return self._read("holding", address, count)

    async def read_input_registers(self, address: int, count: int) -> list[int]:
        """Record and serve or reject an input-register read."""
        return self._read("input", address, count)

    def _read(self, space: str, address: int, count: int) -> list[int]:
        self.requests.append((space, address, count))
        for register in range(address, address + count):
            if register in self.rejected_addresses:
                raise ModbusExceptionError.from_code(
                    2,
                    f"register {register} unsupported",
                )
        return [register % 100 for register in range(address, address + count)]


def test_subsystems_export_and_order() -> None:
    """SUBSYSTEMS is exported at both levels with all 11 unique subsystems in order."""
    assert SUBSYSTEMS is MODEL_SUBSYSTEMS
    assert isinstance(SUBSYSTEMS, tuple)
    assert SUBSYSTEMS == (
        "system",
        "heat_pump",
        "heating_circuit",
        "heating_circuit2",
        "heating_circuit3",
        "heating_circuit4",
        "heating_circuit5",
        "domestic_hot_water",
        "second_heat_source",
        "statistics",
        "io",
    )
    assert len(SUBSYSTEMS) == 11
    assert len(set(SUBSYSTEMS)) == len(SUBSYSTEMS)


def test_unknown_subsystem_raises_value_error() -> None:
    """Passing an unrecognized subsystem name raises ValueError."""
    with pytest.raises(ValueError, match="Unknown Weishaupt subsystem"):
        Weishaupt(InspectableUnit(), ("system", "nonexistent"))


async def test_duplicate_readings_are_deduplicated_and_polled_once() -> None:
    """Duplicate subsystem names keep first-seen order and do not duplicate polls."""
    dedup_unit = InspectableUnit()
    dedup_device = Weishaupt(dedup_unit, ("system", "heat_pump", "system", "heat_pump"))

    baseline_unit = InspectableUnit()
    baseline_device = Weishaupt(baseline_unit, ("system", "heat_pump"))

    assert dedup_device.readings == ("system", "heat_pump")
    assert dedup_device.active_input_components == ("system_input", "heat_pump_input")
    assert dedup_device.active_config_components == (
        "system_config",
        "heat_pump_config",
    )
    assert dedup_device.active_components == (
        "system_input",
        "heat_pump_input",
        "system_config",
        "heat_pump_config",
    )

    await dedup_device.async_update()
    await baseline_device.async_update()
    assert dedup_unit.requests == baseline_unit.requests

    dedup_unit.requests.clear()
    baseline_unit.requests.clear()
    await dedup_device.async_update()
    await baseline_device.async_update()
    assert dedup_unit.requests == baseline_unit.requests


async def test_introspection_after_disabling_unsupported_component() -> None:
    """A fully rejected component becomes inactive with empty supported_fields."""
    unit = InspectableUnit(
        rejected_addresses={
            DomesticHotWaterInput.target_temperature.address,
            DomesticHotWaterInput.temperature.address,
        }
    )
    device = Weishaupt(unit, ("system", "domestic_hot_water"))

    await device.async_update()

    assert device.active_input_components == ("system_input",)
    assert device.active_config_components == (
        "system_config",
        "domestic_hot_water_config",
    )
    assert device.active_components == (
        "system_input",
        "system_config",
        "domestic_hot_water_config",
    )
    assert device.is_component_active("system_input") is True
    assert device.is_component_active("domestic_hot_water_input") is False
    assert device.is_component_active("domestic_hot_water_config") is True
    assert device.is_component_active("unknown_component") is False
    assert device.supported_fields("domestic_hot_water_input") == frozenset()
    assert device.supported_fields("unknown_component") == frozenset()


async def test_supported_fields_excludes_dropped_register() -> None:
    """Dropping a single unsupported register excludes only that field from supported_fields."""
    unit = InspectableUnit(rejected_addresses={SystemStatus.warning.address})
    device = Weishaupt(unit, ("system",))

    await device.async_update()

    assert device.is_component_active("system_input") is True
    fields = device.supported_fields("system_input")
    assert isinstance(fields, frozenset)
    assert fields == frozenset(
        {
            "outside_temperature",
            "intake_temperature",
            "error",
            "error_free",
            "operating_display",
        }
    )
    assert "warning" not in fields


@pytest.mark.parametrize(
    ("layout", "expected_configs", "expected_config_fields"),
    [
        pytest.param(
            PumpLayout.STANDARD,
            ("heat_pump_config",),
            {
                "heat_pump_config": frozenset(HeatPumpConfig.declared_fields),
                "wsb_pump_settings": frozenset(),
            },
            id="standard",
        ),
        pytest.param(
            PumpLayout.WSB_UNVERIFIED,
            (),
            {
                "heat_pump_config": frozenset(),
                "wsb_pump_settings": frozenset(),
            },
            id="wsb_unverified",
        ),
        pytest.param(
            PumpLayout.WSB_43103,
            ("wsb_pump_settings",),
            {
                "heat_pump_config": frozenset(),
                "wsb_pump_settings": frozenset(WsbPumpSettings.declared_fields),
            },
            id="wsb_43103",
        ),
    ],
)
async def test_introspection_across_pump_layouts(
    layout: PumpLayout,
    expected_configs: tuple[str, ...],
    expected_config_fields: dict[str, frozenset[str]],
) -> None:
    """Active components and supported fields accurately reflect PumpLayout."""
    device = Weishaupt(InspectableUnit(), ("heat_pump",), pump_layout=layout)

    assert device.active_input_components == ("heat_pump_input",)
    assert device.active_config_components == expected_configs
    assert device.active_components == ("heat_pump_input", *expected_configs)

    await device.async_update()

    assert device.is_component_active("heat_pump_input") is True
    assert device.supported_fields("heat_pump_input") == frozenset(
        HeatPumpInput.declared_fields
    )
    for component_name, expected_fields in expected_config_fields.items():
        assert device.is_component_active(component_name) is (
            component_name in expected_configs
        )
        assert device.supported_fields(component_name) == expected_fields
