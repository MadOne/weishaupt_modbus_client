"""Tests for component probing and setup resilience in Weishaupt devices."""

from modbus_connection.exceptions import (
    GatewayPathUnavailableError,
    IllegalDataAddressError,
    ModbusConnectionError,
    ModbusError,
    ModbusExceptionError,
    ModbusTimeoutError,
    ReadBlock,
    ServerDeviceBusyError,
)
from modbus_connection.model import Component, gauge
import pytest

from weishaupt_modbus_client import (
    DomesticHotWaterInput,
    IOConfig,
    IOInput,
    SysError,
    SystemConfig,
    SystemStatus,
    Weishaupt,
    WeishauptComponent,
)
from weishaupt_modbus_client.model.device import (
    _can_read,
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
        pytest.param(6, id="server_device_busy"),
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
        pytest.param(ServerDeviceBusyError(6, "device busy"), id="busy"),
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


async def test_probe_avoids_multi_register_reads_over_unsupported_io_registers() -> (
    None
):
    """Single-register probing skips unsupported IO registers before block reads.

    Reproduces WSB firmware 5.3 where 35105/35106 and 45105/45106 return code 2
    individually, while multi-register reads ending on a missing register return
    code 10 and multi-register reads starting on a missing register return code 6.
    """
    missing = {
        IOInput.output_h1_4.address,
        IOInput.output_h1_5.address,
        IOConfig.output_h1_4.address,
        IOConfig.output_h1_5.address,
    }

    class WsbFirmware53Unit(FakeModbusUnit):
        """Synthetic WSB controller with block-dependent exception codes."""

        def __init__(self) -> None:
            super().__init__()
            self.requests: list[tuple[str, int, int]] = []

        async def read_holding_registers(self, address: int, count: int) -> list[int]:
            return self._read("holding", address, count)

        async def read_input_registers(self, address: int, count: int) -> list[int]:
            return self._read("input", address, count)

        def _read(self, space: str, address: int, count: int) -> list[int]:
            self.requests.append((space, address, count))
            if count > 1:
                if address in missing:
                    raise ServerDeviceBusyError(
                        6, f"busy on {space} {address}..+{count}"
                    )
                if any(reg in missing for reg in range(address, address + count)):
                    raise GatewayPathUnavailableError(
                        10, f"gateway path unavailable on {space} {address}..+{count}"
                    )
            elif address in missing:
                raise IllegalDataAddressError(2, f"unsupported {space} {address}")
            return [reg % 100 for reg in range(address, address + count)]

    unit = WsbFirmware53Unit()
    device = Weishaupt(unit, ("io",))

    report = await device.async_update()

    assert report.updated == {"io_input", "io_config"}
    assert not report.failed
    expected_fields = frozenset(
        {
            "sg_ready_1",
            "sg_ready_2",
            "output_h1_2",
            "output_h1_3",
            "input_de1",
            "input_de2",
        }
    )
    assert device.supported_fields("io_input") == expected_fields
    assert device.supported_fields("io_config") == expected_fields
    assert not any(
        count > 1 and any(reg in missing for reg in range(address, address + count))
        for _, address, count in unit.requests
    )

    unit.requests.clear()
    second_report = await device.async_update()
    assert second_report.updated == {"io_input", "io_config"}
    assert not second_report.failed
    assert unit.requests == [
        ("input", 35101, 4),
        ("input", 35107, 2),
        ("holding", 45101, 4),
        ("holding", 45107, 2),
    ]
