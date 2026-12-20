"""Tests for PumpLayout and Weishaupt heat pump configuration layouts."""

import pytest

from weishaupt_modbus_client import (
    HeatPumpConfig,
    PumpLayout,
    Weishaupt,
    WsbPumpSettings,
)

from .fake_unit import FakeModbusUnit


class RecordingUnit(FakeModbusUnit):
    """Synthetic Modbus unit that records register reads."""

    def __init__(self) -> None:
        """Initialize the request trace."""
        super().__init__()
        self.holding_reads: list[tuple[int, int]] = []
        self.input_reads: list[tuple[int, int]] = []

    async def read_holding_registers(self, address: int, count: int) -> list[int]:
        """Record a holding-register read and return synthetic values."""
        self.holding_reads.append((address, count))
        return [register % 100 for register in range(address, address + count)]

    async def read_input_registers(self, address: int, count: int) -> list[int]:
        """Record an input-register read and return synthetic values."""
        self.input_reads.append((address, count))
        return [register % 100 for register in range(address, address + count)]


@pytest.mark.parametrize(
    ("layout", "expected"),
    [
        (PumpLayout.STANDARD, "standard"),
        (PumpLayout.WSB_UNVERIFIED, "wsb_unverified"),
        (PumpLayout.WSB_43103, "wsb_43103"),
    ],
)
def test_pump_layout_is_strenum(layout: PumpLayout, expected: str) -> None:
    """PumpLayout members are strings and round-trip from their string values."""
    assert isinstance(layout, str)
    assert layout == expected
    assert layout.value == expected
    assert PumpLayout(expected) is layout


async def test_standard_pump_layout() -> None:
    """STANDARD layout exposes HeatPumpConfig and polls it."""
    unit = RecordingUnit()
    device = Weishaupt(unit, ("heat_pump",), pump_layout=PumpLayout.STANDARD)

    assert device.pump_layout is PumpLayout.STANDARD
    assert isinstance(device.heat_pump_config, HeatPumpConfig)
    assert device.wsb_pump_settings is None

    report = await device.async_update()
    assert report.updated == {"heat_pump_input", "heat_pump_config"}
    assert not report.failed


async def test_wsb_unverified_pump_layout() -> None:
    """WSB_UNVERIFIED layout omits both configs and performs zero holding reads."""
    unit = RecordingUnit()
    device = Weishaupt(unit, ("heat_pump",), pump_layout=PumpLayout.WSB_UNVERIFIED)

    assert device.pump_layout is PumpLayout.WSB_UNVERIFIED
    assert device.heat_pump_config is None
    assert device.wsb_pump_settings is None

    report = await device.async_update()
    assert report.updated == {"heat_pump_input"}
    assert not report.failed
    assert unit.holding_reads == []


async def test_wsb_43103_pump_layout() -> None:
    """WSB_43103 layout exposes WsbPumpSettings and only reads 43103..43105."""
    unit = RecordingUnit()
    device = Weishaupt(unit, ("heat_pump",), pump_layout=PumpLayout.WSB_43103)

    assert device.pump_layout is PumpLayout.WSB_43103
    assert device.heat_pump_config is None
    assert isinstance(device.wsb_pump_settings, WsbPumpSettings)

    report = await device.async_update()
    assert report.updated == {"heat_pump_input", "wsb_pump_settings"}
    assert not report.failed

    read_addresses = {
        register
        for start, count in unit.holding_reads
        for register in range(start, start + count)
    }
    assert read_addresses == {43103, 43104, 43105}
