"""Tests for controller read limits through the Weishaupt polling path."""

from modbus_connection.exceptions import ModbusExceptionError

from weishaupt_modbus_client import SUBSYSTEMS, Weishaupt

from .fake_unit import FakeModbusUnit


def _register_value(register: int) -> int:
    """Return a deterministic value that stays distinct across HK1..HK5."""
    if 31101 <= register <= 31599:
        circuit = (register - 31000) // 100
        return circuit * 10 + (register % 100)
    return register % 100


class FiveRegisterUnit(FakeModbusUnit):
    """Synthetic controller enforcing the documented request length."""

    def __init__(self) -> None:
        """Initialise the synthetic controller and its request trace."""
        super().__init__()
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
        return [
            _register_value(register) for register in range(address, address + count)
        ]


async def test_poll_every_report_with_five_register_limit() -> None:
    """Refresh every report without changing offset or word order."""
    unit = FiveRegisterUnit()
    device = Weishaupt(unit, SUBSYSTEMS)
    report = await device.async_update()

    expected = {f"{name}_input" for name in SUBSYSTEMS} | {
        f"{name}_config" for name in SUBSYSTEMS if name != "statistics"
    }
    assert report.updated == expected, report.failed
    assert not report.failed
    assert all(1 <= count <= 5 for _, _, count in unit.requests)
    assert device.heat_pump_input.power_request == 3

    flow_temperatures = (
        device.heating_circuit_input.flow_temperature,
        device.heating_circuit2_input.flow_temperature,
        device.heating_circuit3_input.flow_temperature,
        device.heating_circuit4_input.flow_temperature,
        device.heating_circuit5_input.flow_temperature,
    )
    assert flow_temperatures == (1.5, 2.5, 3.5, 4.5, 5.5)
    assert len(set(flow_temperatures)) == 5

    requested_bases = {(space, address) for space, address, _ in unit.requests}
    for base in (31101, 31201, 31301, 31401, 31501):
        assert ("input", base) in requested_bases
    for base in (41101, 41201, 41301, 41401, 41501):
        assert ("holding", base) in requested_bases


async def test_failed_report_recovers_without_hiding_system() -> None:
    """An independently failed report recovers on its next successful read."""
    unit = FiveRegisterUnit()
    device = Weishaupt(unit, ("system", "domestic_hot_water"))

    all_components = {
        "system_input",
        "system_config",
        "domestic_hot_water_input",
        "domestic_hot_water_config",
    }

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


async def test_update_readings_and_settings_independently() -> None:
    """Readings and settings can be polled separately and merged into one report."""
    unit = FiveRegisterUnit()
    device = Weishaupt(unit, ("system", "heat_pump"))
    await device.async_update()

    unit.requests.clear()
    readings_report = await device.async_update_readings()
    assert unit.requests
    assert all(space == "input" for space, _, _ in unit.requests)
    assert readings_report.updated == {"system_input", "heat_pump_input"}
    assert not readings_report.failed

    unit.requests.clear()
    settings_report = await device.async_update_settings()
    assert unit.requests
    assert all(space == "holding" for space, _, _ in unit.requests)
    assert settings_report.updated == {"system_config", "heat_pump_config"}
    assert not settings_report.failed

    unit.requests.clear()
    merged = await device.async_update_readings()
    merged_result = await device.async_update_settings(merged)
    assert merged_result is merged
    assert merged_result.updated == {
        "system_input",
        "heat_pump_input",
        "system_config",
        "heat_pump_config",
    }
    assert not merged_result.failed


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


async def test_first_update_does_not_double_poll() -> None:
    """Initial async_update reuses setup reads once and notifies listeners."""
    unit = FiveRegisterUnit()
    device = Weishaupt(unit, ("system",))
    input_notifications = 0
    config_notifications = 0

    def on_input() -> None:
        nonlocal input_notifications
        input_notifications += 1

    def on_config() -> None:
        nonlocal config_notifications
        config_notifications += 1

    device.system_input.add_update_listener(on_input)
    device.system_config.add_update_listener(on_config)

    expected_probe_and_seed_requests = [
        ("input", 30001, 1),
        ("input", 30002, 1),
        ("input", 30003, 1),
        ("input", 30004, 1),
        ("input", 30005, 1),
        ("input", 30006, 1),
        ("input", 30001, 5),
        ("input", 30006, 1),
        ("holding", 40001, 1),
        ("holding", 40002, 1),
        ("holding", 40001, 2),
    ]
    expected_poll_requests = [
        ("input", 30001, 5),
        ("input", 30006, 1),
        ("holding", 40001, 2),
    ]

    first = await device.async_update()
    assert first.updated == {"system_input", "system_config"}
    assert not first.failed
    assert unit.requests == expected_probe_and_seed_requests
    assert input_notifications == 1
    assert config_notifications == 1

    unit.requests.clear()
    second = await device.async_update()
    assert second.updated == {"system_input", "system_config"}
    assert not second.failed
    assert unit.requests == expected_poll_requests
    assert input_notifications == 2
    assert config_notifications == 2


async def test_seeded_reads_are_consumed_per_poll_kind() -> None:
    """Calling readings then settings consumes each seeded group independently."""
    unit = FiveRegisterUnit()
    device = Weishaupt(unit, ("system",))

    first_readings = await device.async_update_readings()
    assert first_readings.updated == {"system_input"}
    assert unit.requests == [
        ("input", 30001, 1),
        ("input", 30002, 1),
        ("input", 30003, 1),
        ("input", 30004, 1),
        ("input", 30005, 1),
        ("input", 30006, 1),
        ("input", 30001, 5),
        ("input", 30006, 1),
        ("holding", 40001, 1),
        ("holding", 40002, 1),
        ("holding", 40001, 2),
    ]

    unit.requests.clear()
    second_readings = await device.async_update_readings()
    assert second_readings.updated == {"system_input"}
    assert unit.requests == [("input", 30001, 5), ("input", 30006, 1)]

    unit.requests.clear()
    first_settings = await device.async_update_settings()
    assert first_settings.updated == {"system_config"}
    assert unit.requests == []

    unit.requests.clear()
    second_settings = await device.async_update_settings()
    assert second_settings.updated == {"system_config"}
    assert unit.requests == [("holding", 40001, 2)]
