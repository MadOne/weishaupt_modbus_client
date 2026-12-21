"""Tests for component probing and setup resilience in Weishaupt devices."""

from modbus_connection.exceptions import (
    GatewayPathUnavailableError,
    IllegalDataAddressError,
    ModbusConnectionError,
    ModbusError,
    ModbusExceptionError,
    ModbusTimeoutError,
    ReadBlock,
)
from modbus_connection.model import Component, gauge
import pytest

from weishaupt_modbus_client import (
    DomesticHotWaterInput,
    IOInput,
    SysError,
    SystemConfig,
    SystemStatus,
    Weishaupt,
    WeishauptComponent,
)
from weishaupt_modbus_client.model.device import (
    _can_read,
    _overlaps,
    _probe_component,
)

from .fake_unit import FakeModbusUnit


class ConfigurableUnit(FakeModbusUnit):
    """Synthetic Modbus unit with configurable register failures and span rules."""

    def __init__(
        self,
        *,
        values: dict[int, int] | None = None,
        rejected_addresses: dict[int, int] | None = None,
        reject_multi_register_code: int | None = None,
        reject_multi_register_spaces: set[str] | None = None,
        transient_error: Exception | None = None,
    ) -> None:
        """Configure register responses and fault injection."""
        super().__init__()
        self.values = values or {}
        self.rejected_addresses = rejected_addresses or {}
        self.reject_multi_register_code = reject_multi_register_code
        self.reject_multi_register_spaces = reject_multi_register_spaces or {
            "input",
            "holding",
        }
        self.transient_error = transient_error
        self.requests: list[tuple[str, int, int]] = []

    async def read_holding_registers(self, address: int, count: int) -> list[int]:
        """Serve or reject a holding-register read."""
        return self._read("holding", address, count)

    async def read_input_registers(self, address: int, count: int) -> list[int]:
        """Serve or reject an input-register read."""
        return self._read("input", address, count)

    def _read(self, space: str, address: int, count: int) -> list[int]:
        self.requests.append((space, address, count))
        if self.transient_error is not None:
            raise self.transient_error
        if (
            self.reject_multi_register_code is not None
            and count > 1
            and space in self.reject_multi_register_spaces
        ):
            raise ModbusExceptionError.from_code(
                self.reject_multi_register_code,
                f"multi-register read rejected ({space} {address} count={count})",
            )
        for register in range(address, address + count):
            if register in self.rejected_addresses:
                code = self.rejected_addresses[register]
                raise ModbusExceptionError.from_code(
                    code,
                    f"register {register} rejected with code {code}",
                )
        return [
            self.values.get(register, register % 100)
            for register in range(address, address + count)
        ]


async def test_probe_drops_single_unsupported_field_from_multi_register_block() -> None:
    """Dropping one unsupported register from a multi-register block keeps all siblings."""
    unit = ConfigurableUnit(
        values={
            SystemStatus.outside_temperature.address: 150,
            SystemStatus.intake_temperature.address: 140,
            SystemStatus.error.address: 65535,
            SystemStatus.error_free.address: 1,
            SystemStatus.operating_display.address: 10,
        },
        rejected_addresses={SystemStatus.warning.address: 2},
    )
    device = Weishaupt(unit, ("system",))

    report = await device.async_update()

    assert report.updated == {"system_input", "system_config"}
    assert not report.failed
    assert any(space == "input" and count > 1 for space, _, count in unit.requests)
    assert device.system_input.outside_temperature == 15.0
    assert device.system_input.intake_temperature == 14.0
    assert device.system_input.error is SysError.NO_ERROR
    assert device.system_input.warning is None
    assert device.system_input.error_free == 1
    assert device.system_input.operating_display == 10


async def test_probe_disables_fully_unsupported_component() -> None:
    """A component whose fields all fail with code 2 is disabled without affecting others."""
    unit = ConfigurableUnit(
        rejected_addresses={
            DomesticHotWaterInput.target_temperature.address: 2,
            DomesticHotWaterInput.temperature.address: 2,
        }
    )
    device = Weishaupt(unit, ("system", "domestic_hot_water"))

    report = await device.async_update()

    assert report.updated == {
        "system_input",
        "system_config",
        "domestic_hot_water_config",
    }
    assert not report.failed


async def test_probe_handles_illegal_function_error() -> None:
    """IllegalFunctionError (code 1) drops unsupported fields or disables a component."""
    unit = ConfigurableUnit(
        rejected_addresses={
            DomesticHotWaterInput.target_temperature.address: 1,
            DomesticHotWaterInput.temperature.address: 1,
            SystemStatus.warning.address: 1,
        }
    )
    device = Weishaupt(unit, ("system", "domestic_hot_water"))

    report = await device.async_update()

    assert report.updated == {
        "system_input",
        "system_config",
        "domestic_hot_water_config",
    }
    assert not report.failed
    assert device.system_input.warning is None
    assert device.system_input.outside_temperature is not None


async def test_probe_handles_illegal_data_value_error_on_single_field() -> None:
    """IllegalDataValueError (code 3) on one register drops only that field."""
    unit = ConfigurableUnit(
        rejected_addresses={SystemStatus.warning.address: 3},
    )
    device = Weishaupt(unit, ("system",))

    report = await device.async_update()

    assert report.updated == {"system_input", "system_config"}
    assert not report.failed
    assert device.system_input.warning is None
    assert device.system_input.outside_temperature is not None


async def test_probe_block_none_drops_unsupported_field(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When err.block is None, _probe_component checks all kept fields."""
    unit = ConfigurableUnit(
        values={
            SystemStatus.outside_temperature.address: 100,
            SystemStatus.intake_temperature.address: 90,
            SystemStatus.error.address: 65535,
            SystemStatus.error_free.address: 1,
            SystemStatus.operating_display.address: 10,
        },
        rejected_addresses={SystemStatus.warning.address: 2},
    )
    device = Weishaupt(unit, ("system",))
    component = device.system_input
    original_update = component.async_update
    failed_once = False

    async def fail_without_block(*, notify: bool = True) -> None:
        nonlocal failed_once
        if not failed_once:
            failed_once = True
            raise IllegalDataAddressError(2, "rejected without block", block=None)
        await original_update(notify=notify)

    monkeypatch.setattr(component, "async_update", fail_without_block)

    assert await _probe_component(component) is True
    assert "warning" not in component.resolved_fields
    assert component.outside_temperature == 10.0
    assert component.warning is None


async def test_probe_block_none_falls_back_to_single_register_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When err.block is None and every field is readable, _probe_component sets max_span=1."""
    unit = ConfigurableUnit(
        values={
            SystemStatus.outside_temperature.address: 100,
            SystemStatus.intake_temperature.address: 90,
            SystemStatus.error.address: 65535,
            SystemStatus.warning.address: 65535,
            SystemStatus.error_free.address: 1,
            SystemStatus.operating_display.address: 10,
        }
    )
    device = Weishaupt(unit, ("system",))
    component = device.system_input
    original_update = component.async_update

    async def fail_until_single_span(*, notify: bool = True) -> None:
        if component.max_span > 1:
            raise IllegalDataAddressError(2, "multi-register rejected", block=None)
        await original_update(notify=notify)

    monkeypatch.setattr(component, "async_update", fail_until_single_span)

    assert await _probe_component(component) is True
    assert component.max_span == 1
    assert component.outside_temperature == 10.0
    assert component.warning is SysError.NO_ERROR


@pytest.mark.parametrize(
    "exception_code",
    [
        pytest.param(1, id="illegal_function"),
        pytest.param(2, id="illegal_data_address"),
        pytest.param(3, id="illegal_data_value"),
        pytest.param(10, id="gateway_path_unavailable"),
    ],
)
async def test_probe_falls_back_to_single_register_reads_on_block_rejection(
    exception_code: int,
) -> None:
    """When multi-register reads fail but single reads succeed, component falls back to max_span=1."""
    unit = ConfigurableUnit(
        values={
            SystemStatus.outside_temperature.address: 125,
            SystemStatus.intake_temperature.address: 115,
            SystemStatus.error.address: 65535,
            SystemStatus.warning.address: 65535,
            SystemStatus.error_free.address: 1,
            SystemStatus.operating_display.address: 10,
        },
        reject_multi_register_code=exception_code,
        reject_multi_register_spaces={"input"},
    )
    device = Weishaupt(unit, ("system",))

    report = await device.async_update()

    assert report.updated == {"system_input", "system_config"}
    assert not report.failed
    assert device.system_input.max_span == 1
    assert device.system_input.outside_temperature == 12.5
    assert device.system_input.intake_temperature == 11.5
    assert device.system_input.error is SysError.NO_ERROR
    assert device.system_input.warning is SysError.NO_ERROR
    assert device.system_input.error_free == 1
    assert device.system_input.operating_display == 10

    unit.requests.clear()
    second_report = await device.async_update()
    assert second_report.updated == {"system_input", "system_config"}
    assert not second_report.failed
    input_counts = [count for space, _, count in unit.requests if space == "input"]
    assert input_counts
    assert all(count == 1 for count in input_counts)


@pytest.mark.parametrize(
    ("block", "expected_attempts", "expected_max_span"),
    [
        pytest.param(None, 2, 1, id="block_none_exhausts_single_span_fallback"),
        pytest.param(
            ReadBlock("input", 30001, 1),
            1,
            5,
            id="single_register_block_raises_immediately",
        ),
    ],
)
async def test_probe_termination_guard_raises_when_single_reads_still_fail(
    monkeypatch: pytest.MonkeyPatch,
    block: ReadBlock | None,
    expected_attempts: int,
    expected_max_span: int,
) -> None:
    """When single-register reads still fail with all fields readable, _probe_component re-raises."""
    unit = ConfigurableUnit()
    device = Weishaupt(unit, ("system",))
    component = device.system_input
    attempts = 0

    async def always_reject(**_kwargs: bool) -> None:
        nonlocal attempts
        attempts += 1
        raise IllegalDataAddressError(2, "persistent block rejection", block=block)

    monkeypatch.setattr(component, "async_update", always_reject)

    with pytest.raises(IllegalDataAddressError):
        await _probe_component(component)

    assert component.max_span == expected_max_span
    assert attempts == expected_attempts


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(ModbusConnectionError("connection dropped"), id="connection"),
        pytest.param(ModbusTimeoutError("request timed out"), id="timeout"),
    ],
)
async def test_transient_error_during_setup_propagates_without_disabling_components(
    error: ModbusError,
) -> None:
    """Transient I/O errors propagate out of setup and allow clean retry."""
    unit = ConfigurableUnit(transient_error=error)
    device = Weishaupt(unit, ("system", "domestic_hot_water"))

    with pytest.raises(type(error)):
        await device.async_update()

    unit.transient_error = None
    report = await device.async_update()

    assert report.updated == {
        "system_input",
        "system_config",
        "domestic_hot_water_input",
        "domestic_hot_water_config",
    }
    assert not report.failed


async def test_probe_disables_fully_unsupported_config_component() -> None:
    """A holding-register config component whose fields all fail is disabled."""
    unit = ConfigurableUnit(
        rejected_addresses={
            SystemConfig.operating_mode.address: 2,
            SystemConfig.pv_setpoint.address: 2,
        }
    )
    device = Weishaupt(unit, ("system",))

    report = await device.async_update()

    assert report.updated == {"system_input"}
    assert not report.failed
    assert device.is_component_active("system_config") is False


async def test_probe_empty_component_returns_false() -> None:
    """Probing a component with no remaining fields returns False."""

    class EmptyComponent(Component):
        """Component declaring no fields."""

    assert await _probe_component(EmptyComponent(ConfigurableUnit())) is False


def test_overlaps_returns_false_for_mismatched_space() -> None:
    """_overlaps returns False when field and block are in different register spaces."""
    device = Weishaupt(ConfigurableUnit(), ("system",))
    field = device.system_input.resolved_fields["outside_temperature"]

    assert _overlaps(field, ReadBlock("holding", field.address, 1)) is False


@pytest.mark.parametrize("space", ["holding", "input", "coil", "discrete"])
async def test_can_read_supports_all_modbus_spaces(space: str) -> None:
    """_can_read dispatches reads across all four Modbus address spaces."""
    unit = ConfigurableUnit()
    assert await _can_read(unit, space, 1, 1) is True


async def test_can_read_rejects_unknown_space() -> None:
    """_can_read raises ValueError for an unsupported Modbus address space."""
    with pytest.raises(ValueError, match="Unsupported Modbus space"):
        await _can_read(ConfigurableUnit(), "unknown", 1, 1)


async def test_probe_drops_field_when_scale_register_is_rejected() -> None:
    """_probe_component drops a field whose scale register is unsupported."""

    class ScaledComponent(WeishauptComponent):
        """Synthetic component with one scaled field and one plain field."""

        register_space = "input"
        plain = gauge(30001, 0.1)
        scaled = gauge(30002, 1.0, scale_register=30010)

    unit = ConfigurableUnit(rejected_addresses={30010: 2})
    component = ScaledComponent(unit)

    assert await _probe_component(component) is True
    assert set(component.resolved_fields) == {"plain"}


async def test_probe_handles_gateway_path_unavailable_on_io_subsystem() -> None:
    """Code 10 on IOInput disables only IOInput while keeping other subsystems active."""
    unit = ConfigurableUnit(
        rejected_addresses=dict.fromkeys(range(35101, 35109), 10),
    )
    device = Weishaupt(unit, ("system", "io"))

    report = await device.async_update()

    assert report.updated == {"system_input", "system_config", "io_config"}
    assert not report.failed
    assert device.is_component_active("io_input") is False
    assert device.is_component_active("io_config") is True


async def test_partial_gateway_error_recovers_on_next_input_poll() -> None:
    """A temporary code 10 must not remove SG-Ready for the device lifetime."""
    unit = ConfigurableUnit(values={35101: 1, 35102: 0}, rejected_addresses={35101: 10})
    device = Weishaupt(unit, ("io",))
    original = device.io_input
    first = await device.async_update()
    assert "io_input" in first.updated
    assert (original.sg_ready_1, original.sg_ready_2) == (None, 0)
    assert "sg_ready_1" not in device.supported_fields("io_input")

    unit.rejected_addresses.clear()
    unit.values[35102] = 1
    unit.requests.clear()
    await device.async_update_settings()
    assert all(space == "holding" for space, _, _ in unit.requests)
    unit.requests.clear()
    result = await device.async_update_readings()
    assert result.updated == {"io_input"}
    assert device.io_input is original
    assert (original.sg_ready_1, original.sg_ready_2) == (1, 1)
    assert len(device.supported_fields("io_input")) == 8
    assert unit.requests == [("input", 35101, 5), ("input", 35106, 3)]

    unit.requests.clear()
    await device.async_update_readings()
    assert unit.requests == [("input", 35101, 5), ("input", 35106, 3)]


async def test_gateway_recheck_is_bounded_and_excludes_illegal_addresses() -> None:
    """Recheck code 10 once, never retry a field rejected with code 2."""
    unit = ConfigurableUnit(rejected_addresses={35101: 10, 35103: 2})
    device = Weishaupt(unit, ("io",))
    await device.async_update_readings()
    unit.requests.clear()
    await device.async_update_readings()
    assert unit.requests.count(("input", 35101, 1)) == 1
    assert all(not start <= 35103 < start + count for _, start, count in unit.requests)
    assert device.io_input.sg_ready_1 is None
    assert device.io_input.sg_ready_2 is not None

    unit.requests.clear()
    await device.async_update_readings()
    assert all(
        not start <= address < start + count
        for _, start, count in unit.requests
        for address in (35101, 35103)
    )
    assert len(device.supported_fields("io_input")) == 6


async def test_io_gateway_block_only_falls_back_without_rereading() -> None:
    """A rejected block with eight readable inputs seeds the first poll once."""
    unit = ConfigurableUnit(
        reject_multi_register_code=10,
        reject_multi_register_spaces={"input"},
    )
    device = Weishaupt(unit, ("io",))
    await device.async_update_readings()
    assert device.io_input.max_span == 1
    assert len(device.supported_fields("io_input")) == 8
    singles = [("input", address, 1) for address in range(35101, 35109)]
    assert [r for r in unit.requests if r[0] == "input"] == [
        ("input", 35101, 5),
        *singles,
    ]
    unit.requests.clear()
    await device.async_update_readings()
    assert unit.requests == singles


async def test_gateway_recheck_keeps_other_components_and_recovers_peer() -> None:
    """One path recovers while a second stays rejected and neighbours update."""
    unit = ConfigurableUnit(rejected_addresses={35101: 10, 35108: 10})
    device = Weishaupt(unit, ("system", "io"))
    await device.async_update()
    del unit.rejected_addresses[35101]
    unit.values.update({35101: 1, 35102: 0})

    report = await device.async_update()
    assert not report.failed
    assert report.updated == {"system_input", "system_config", "io_input", "io_config"}
    assert device.io_input.sg_ready_1 == 1
    assert device.io_input.sg_ready_2 == 0
    assert device.io_input.input_de2 is None
    assert len(device.supported_fields("io_input")) == 7


async def test_gateway_recheck_propagates_transport_error() -> None:
    """A connection failure is never interpreted as an unsupported input."""
    unit = ConfigurableUnit(rejected_addresses={35101: 10})
    device = Weishaupt(unit, ("io",))
    await device.async_update()
    unit.rejected_addresses.clear()
    unit.transient_error = ModbusConnectionError("offline")
    with pytest.raises(ModbusConnectionError):
        await device.async_update_readings()
    unit.transient_error = None
    await device.async_update_readings()
    assert len(device.supported_fields("io_input")) == 8


async def test_new_gateway_failure_during_recheck_keeps_supported_inputs() -> None:
    """A different path failing during confirmation must not silently disappear."""
    unit = ConfigurableUnit(rejected_addresses={35101: 10})
    device = Weishaupt(unit, ("io",))
    await device.async_update()
    unit.rejected_addresses = {35102: 10}
    report = await device.async_update()
    assert isinstance(report.failed["io_input"], GatewayPathUnavailableError)
    assert "sg_ready_2" in device.supported_fields("io_input")
    assert "io_config" in report.updated

    unit.requests.clear()
    assert "io_input" in (await device.async_update_readings()).failed
    assert unit.requests == [("input", 35101, 5)]
    unit.rejected_addresses.clear()
    await device.io_input.async_update()
    assert len(device.supported_fields("io_input")) == 8


async def test_no_readable_inputs_during_recheck_reports_failure() -> None:
    """No fresh value means the input report must not be marked updated."""
    unit = ConfigurableUnit(rejected_addresses={35101: 10})
    device = Weishaupt(unit, ("io",))
    await device.async_update()
    unit.rejected_addresses = dict.fromkeys(range(35101, 35109), 2)
    report = await device.async_update()
    assert "io_input" not in report.updated
    assert isinstance(report.failed["io_input"], IllegalDataAddressError)
    assert "io_config" in report.updated


async def test_direct_confirmation_notifies_on_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A direct component refresh must publish the recovered state."""
    unit = ConfigurableUnit(rejected_addresses={35101: 10})
    device = Weishaupt(unit, ("io",))
    await device.async_update()
    unit.rejected_addresses.clear()
    published: list[int | None] = []
    monkeypatch.setattr(
        device.io_input, "notify", lambda: published.append(device.io_input.sg_ready_1)
    )
    await device.io_input.async_update()
    assert published == [1]


async def test_probe_handles_gateway_path_unavailable_on_partial_io_block() -> None:
    """Code 10 on the first 5 IOInput registers keeps the remaining supported fields."""
    unit = ConfigurableUnit(
        values={
            IOInput.output_h1_5.address: 1,
            IOInput.input_de1.address: 1,
            IOInput.input_de2.address: 0,
        },
        rejected_addresses=dict.fromkeys(range(35101, 35106), 10),
    )
    device = Weishaupt(unit, ("system", "io"))

    report = await device.async_update()

    assert report.updated == {"system_input", "system_config", "io_input", "io_config"}
    assert not report.failed
    assert device.supported_fields("io_input") == frozenset(
        {"output_h1_5", "input_de1", "input_de2"}
    )
    assert device.io_input.output_h1_5 == 1
    assert device.io_input.input_de1 == 1
    assert device.io_input.input_de2 == 0


async def test_total_gateway_outage_raises_and_recovers_with_all_fields_intact() -> (
    None
):
    """When every component returns code 10, setup raises and retries cleanly later."""
    unit = ConfigurableUnit(
        transient_error=GatewayPathUnavailableError(10, "gateway offline"),
    )
    device = Weishaupt(unit, ("system", "io"))

    with pytest.raises(GatewayPathUnavailableError):
        await device.async_update()

    unit.transient_error = None
    report = await device.async_update()

    assert report.updated == {"system_input", "system_config", "io_input", "io_config"}
    assert not report.failed
    assert len(device.supported_fields("system_input")) == 6
    assert len(device.supported_fields("io_input")) == 8
