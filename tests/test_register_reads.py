"""Tests for controller read limits through the Weishaupt polling path."""

import asyncio

from modbus_connection.exceptions import ModbusExceptionError

from weishaupt_modbus_client import SUBSYSTEMS, Weishaupt


class FiveRegisterUnit:
    """Synthetic controller enforcing the documented request length."""

    def __init__(self) -> None:
        """Initialise the synthetic controller and its request trace."""
        self.requests: list[tuple[str, int, int]] = []
        self.missing_hot_water = False

    async def read_holding_registers(self, address: int, count: int) -> list[int]:
        """Record a holding-register read."""
        return self.read("holding", address, count)

    async def read_input_registers(self, address: int, count: int) -> list[int]:
        """Record an input-register read."""
        return self.read("input", address, count)

    def read(self, space: str, address: int, count: int) -> list[int]:
        """Supply an address-dependent value or reject an unsupported block."""
        self.requests.append((space, address, count))
        if count > 5 or (
            self.missing_hot_water
            and space == "input"
            and 32102 in range(address, address + count)
        ):
            raise ModbusExceptionError.from_code(2, "synthetic unsupported read")
        return [register % 100 for register in range(address, address + count)]


def test_poll_every_report_with_five_register_limit() -> None:
    """Refresh every report without changing offset or word order."""
    names = (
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
    unit = FiveRegisterUnit()
    device = Weishaupt(unit, names)
    report = asyncio.run(device.async_update())

    expected = {f"{name}_input" for name in names} | {
        f"{name}_config" for name in names if name != "statistics"
    }
    assert report.updated == expected, report.failed
    assert not report.failed
    assert all(1 <= count <= 5 for _, _, count in unit.requests)
    assert device.heat_pump_input.power_request == 3
    assert device.heating_circuit5_input.flow_temperature == 0.5


def test_failed_report_recovers_without_hiding_system() -> None:
    """An independently failed report recovers on its next successful read."""
    unit = FiveRegisterUnit()
    device = Weishaupt(unit, ("system", "domestic_hot_water"))

    all_components = {
        "system_input",
        "system_config",
        "domestic_hot_water_input",
        "domestic_hot_water_config",
    }

    async def poll_three_times() -> None:
        # The first update runs the one-time setup probe with all registers present;
        # a component rejected during setup would be disabled permanently.
        initial = await device.async_update()
        assert initial.updated == all_components

        unit.missing_hot_water = True
        failed = await device.async_update()
        assert failed.updated == all_components - {"domestic_hot_water_input"}
        assert failed.failed.keys() == {"domestic_hot_water_input"}

        unit.missing_hot_water = False
        recovered = await device.async_update()
        assert recovered.updated == all_components
        assert not recovered.failed

    asyncio.run(poll_three_times())


async def test_heating_circuit_and_statistics_input_read_counts() -> None:
    """Heating circuit and statistics omit undocumented registers and batch contiguously."""
    hc_unit = FiveRegisterUnit()
    hc_device = Weishaupt(hc_unit, ("heating_circuit",))
    await hc_device.async_update()

    hc_unit.requests.clear()
    await hc_device.async_update()
    hc_input_reads = [req for req in hc_unit.requests if req[0] == "input"]
    assert hc_input_reads == [("input", 31101, 5)]
    assert all(
        31106 not in range(address, address + count)
        for _, address, count in hc_input_reads
    )

    stats_unit = FiveRegisterUnit()
    stats_device = Weishaupt(stats_unit, ("statistics",))
    await stats_device.async_update()

    stats_unit.requests.clear()
    await stats_device.async_update()
    stats_input_reads = [req for req in stats_unit.requests if req[0] == "input"]
    assert stats_input_reads == [
        ("input", 36101, 4),
        ("input", 36201, 4),
        ("input", 36301, 4),
        ("input", 36401, 4),
        ("input", 36501, 4),
        ("input", 36601, 4),
        ("input", 36701, 4),
    ]
    assert all(
        36801 not in range(address, address + count)
        for _, address, count in stats_input_reads
    )


async def test_all_subsystems_read_contiguous_blocks_without_gaps() -> None:
    """Contiguous block planning never bridges unmapped gap registers."""
    unit = FiveRegisterUnit()
    device = Weishaupt(unit, SUBSYSTEMS)
    await device.async_update()

    unit.requests.clear()
    await device.async_update()

    declared = {
        (rf.space, rf.address)
        for attr in device.active_components
        for rf in getattr(device, attr).resolved_fields.values()
    }
    polled = {
        (space, address)
        for space, start, count in unit.requests
        for address in range(start, start + count)
    }

    assert polled == declared
    assert all(1 <= count <= 5 for _, _, count in unit.requests)
    assert any(count == 5 for _, _, count in unit.requests)
