"""Weishaupt device model."""

from collections.abc import Iterable
import logging

from modbus_connection import ModbusUnit
from modbus_connection.exceptions import (
    GatewayPathUnavailableError,
    IllegalDataAddressError,
    IllegalDataValueError,
    IllegalFunctionError,
    ReadBlock,
)
from modbus_connection.model import Component, Device, ResolvedField, UpdateReport

from .domestic_hot_water import DomesticHotWaterConfig, DomesticHotWaterInput
from .heat_pump import HeatPumpConfig, HeatPumpInput, PumpLayout, WsbPumpSettings
from .heating_circuit import HeatingCircuitConfig, HeatingCircuitInput
from .io import IOConfig, IOInput
from .second_heat_source import SecondHeatSourceConfig, SecondHeatSourceInput
from .stats import StatisticsInput
from .system import SystemConfig, SystemStatus

_LOGGER = logging.getLogger(__name__)

_PROBE_REJECTION_ERRORS = (
    GatewayPathUnavailableError,
    IllegalDataAddressError,
    IllegalDataValueError,
    IllegalFunctionError,
)

HEATING_CIRCUIT_COUNT = 5
HEATING_CIRCUIT_STRIDE = 100

# Maps each logical subsystem name to its (input_attr, config_attr) pair.
_SUBSYSTEMS: dict[str, tuple[str, str | None]] = {
    "system": ("system_input", "system_config"),
    "heat_pump": ("heat_pump_input", "heat_pump_config"),
    "heating_circuit": ("heating_circuit_input", "heating_circuit_config"),
    "heating_circuit2": ("heating_circuit2_input", "heating_circuit2_config"),
    "heating_circuit3": ("heating_circuit3_input", "heating_circuit3_config"),
    "heating_circuit4": ("heating_circuit4_input", "heating_circuit4_config"),
    "heating_circuit5": ("heating_circuit5_input", "heating_circuit5_config"),
    "domestic_hot_water": ("domestic_hot_water_input", "domestic_hot_water_config"),
    "second_heat_source": ("second_heat_source_input", "second_heat_source_config"),
    "statistics": ("statistics_input", None),
    "io": ("io_input", "io_config"),
}

SUBSYSTEMS: tuple[str, ...] = tuple(_SUBSYSTEMS)


def _overlaps(field: ResolvedField, block: ReadBlock) -> bool:
    """Return whether ``field`` (or its scale register) overlaps ``block``."""
    if field.space != block.space:
        return False
    block_end = block.address + block.count
    if field.address < block_end and field.address + field.count > block.address:
        return True
    return (
        field.scale_address is not None
        and block.address <= field.scale_address < block_end
    )


async def _can_read(
    unit: ModbusUnit,
    space: str,
    address: int,
    count: int,
) -> bool:
    """Return False if the controller refuses the address or function."""
    try:
        match space:
            case "holding":
                await unit.read_holding_registers(address, count)
            case "input":
                await unit.read_input_registers(address, count)
            case "coil":
                await unit.read_coils(address, count)
            case "discrete":
                await unit.read_discrete_inputs(address, count)
            case _:
                raise ValueError(f"Unsupported Modbus space: {space!r}")
    except _PROBE_REJECTION_ERRORS:
        return False
    return True


async def _find_unsupported(
    component: Component,
    names: Iterable[str],
) -> set[str]:
    """Return the subset of ``names`` rejected by individual reads."""
    unsupported: set[str] = set()
    for name in names:
        rf = component.resolved_fields[name]
        ok = await _can_read(
            component.modbus_unit,
            rf.space,
            rf.address,
            rf.count,
        )
        if ok and rf.scale_address is not None:
            ok = await _can_read(
                component.modbus_unit,
                rf.space,
                rf.scale_address,
                1,
            )
        if not ok:
            unsupported.add(name)
    return unsupported


async def _probe_component(
    component: Component,
    gateway_errors: list[GatewayPathUnavailableError] | None = None,
) -> bool:
    """Probe ``component`` once and drop registers the device rejects.

    Returns True if at least one field is supported, False if none is.
    """
    kept = list(component.resolved_fields)
    if not kept:
        return False

    while True:
        try:
            await component.async_update(notify=False)
        except _PROBE_REJECTION_ERRORS as err:
            if isinstance(err, GatewayPathUnavailableError):
                if gateway_errors is not None:
                    gateway_errors.append(err)
                if isinstance(component, IOInput):
                    return await component.async_probe_gateway()

            block = err.block
            if block is None:
                candidates = kept
            else:
                candidates = [
                    name
                    for name in kept
                    if _overlaps(component.resolved_fields[name], block)
                ] or kept

            unsupported = await _find_unsupported(component, candidates)

            if not unsupported:
                if component.max_span > 1 and (block is None or block.count > 1):
                    _LOGGER.warning(
                        "%s: controller rejected multi-register read; "
                        "falling back to single-register reads",
                        type(component).__name__,
                    )
                    component.max_span = 1
                    component.restrict_fields(kept)
                    continue
                raise

            # Before mutating a component on full-block code 10, check remaining
            # fields so a total gateway outage leaves components intact for retry.
            if isinstance(err, GatewayPathUnavailableError) and len(unsupported) == len(
                candidates
            ):
                remaining = [name for name in kept if name not in unsupported]
                if remaining:
                    unsupported |= await _find_unsupported(component, remaining)

            _LOGGER.debug(
                "%s: dropping unsupported fields: %s",
                type(component).__name__,
                sorted(unsupported),
            )
            kept = [name for name in kept if name not in unsupported]
            if not kept:
                return False
            component.restrict_fields(kept)
        else:
            return True


class Weishaupt(Device):
    """Weishaupt WBB device reached through a ModbusUnit."""

    def __init__(
        self,
        unit: ModbusUnit,
        readings: Iterable[str],
        *,
        pump_layout: PumpLayout = PumpLayout.STANDARD,
    ) -> None:
        """Initialize a Weishaupt device model for the requested subsystems."""
        super().__init__(unit)
        self._readings = tuple(dict.fromkeys(readings))
        self._pump_layout = pump_layout
        self._seeded_attrs: set[str] = set()

        self.system_input = SystemStatus(unit)
        self.system_config = SystemConfig(unit)

        self.heat_pump_input = HeatPumpInput(unit)
        self.heat_pump_config: HeatPumpConfig | None = (
            HeatPumpConfig(unit) if pump_layout is PumpLayout.STANDARD else None
        )
        self.wsb_pump_settings: WsbPumpSettings | None = (
            WsbPumpSettings(unit) if pump_layout is PumpLayout.WSB_43103 else None
        )

        self.heating_circuit_inputs = tuple(
            HeatingCircuitInput(unit, base_offset=i * HEATING_CIRCUIT_STRIDE)
            for i in range(HEATING_CIRCUIT_COUNT)
        )
        self.heating_circuit_configs = tuple(
            HeatingCircuitConfig(unit, base_offset=i * HEATING_CIRCUIT_STRIDE)
            for i in range(HEATING_CIRCUIT_COUNT)
        )
        self.heating_circuit_input = self.heating_circuit_inputs[0]
        self.heating_circuit_config = self.heating_circuit_configs[0]
        self.heating_circuit2_input = self.heating_circuit_inputs[1]
        self.heating_circuit2_config = self.heating_circuit_configs[1]
        self.heating_circuit3_input = self.heating_circuit_inputs[2]
        self.heating_circuit3_config = self.heating_circuit_configs[2]
        self.heating_circuit4_input = self.heating_circuit_inputs[3]
        self.heating_circuit4_config = self.heating_circuit_configs[3]
        self.heating_circuit5_input = self.heating_circuit_inputs[4]
        self.heating_circuit5_config = self.heating_circuit_configs[4]

        self.domestic_hot_water_input = DomesticHotWaterInput(unit)
        self.domestic_hot_water_config = DomesticHotWaterConfig(unit)

        self.second_heat_source_input = SecondHeatSourceInput(unit)
        self.second_heat_source_config = SecondHeatSourceConfig(unit)

        self.statistics_input = StatisticsInput(unit)

        self.io_input = IOInput(unit)
        self.io_config = IOConfig(unit)

        self._input_attrs: list[str] = []
        self._config_attrs: list[str] = []
        for name in self._readings:
            if name not in _SUBSYSTEMS:
                raise ValueError(f"Unknown Weishaupt subsystem: {name!r}")
            input_attr, config_attr = _SUBSYSTEMS[name]
            self._input_attrs.append(input_attr)
            if name == "heat_pump" and pump_layout is not PumpLayout.STANDARD:
                # Never probe generic writable fields at conflicting WSB addresses.
                if pump_layout is PumpLayout.WSB_43103:
                    self._config_attrs.append("wsb_pump_settings")
                continue
            if config_attr is not None:
                self._config_attrs.append(config_attr)

    @property
    def pump_layout(self) -> PumpLayout:
        """Return the configured heat pump register layout."""
        return self._pump_layout

    @property
    def readings(self) -> tuple[str, ...]:
        """Return the deduplicated subsystem names requested for this device."""
        return self._readings

    @property
    def active_input_components(self) -> tuple[str, ...]:
        """Return the active input component attribute names."""
        return tuple(self._input_attrs)

    @property
    def active_config_components(self) -> tuple[str, ...]:
        """Return the active config component attribute names."""
        return tuple(self._config_attrs)

    @property
    def active_components(self) -> tuple[str, ...]:
        """Return all active input and config component attribute names."""
        return self.active_input_components + self.active_config_components

    def is_component_active(self, component_name: str) -> bool:
        """Return whether ``component_name`` is currently active."""
        return (
            component_name in self._input_attrs or component_name in self._config_attrs
        )

    def supported_fields(self, component_name: str) -> frozenset[str]:
        """Return the active field names for ``component_name``, or empty if inactive."""
        if not self.is_component_active(component_name):
            return frozenset()
        component: Component = getattr(self, component_name)
        if isinstance(component, IOInput):
            return frozenset(component.resolved_fields) - component.pending_inputs
        return frozenset(component.resolved_fields)

    async def _async_setup(self) -> None:
        """Probe active input and config components once."""
        gateway_errors: list[GatewayPathUnavailableError] = []
        active_inputs: list[str] = []
        for attr in self._input_attrs:
            if await _probe_component(getattr(self, attr), gateway_errors):
                active_inputs.append(attr)
            else:
                _LOGGER.debug("Disabling unsupported component: %s", attr)

        active_configs: list[str] = []
        for attr in self._config_attrs:
            if await _probe_component(getattr(self, attr), gateway_errors):
                active_configs.append(attr)
            else:
                _LOGGER.debug("Disabling unsupported component: %s", attr)

        if not active_inputs and not active_configs and gateway_errors:
            raise gateway_errors[0]

        self._input_attrs = active_inputs
        self._config_attrs = active_configs
        self._seeded_attrs = set(active_inputs) | set(active_configs)

    async def _async_poll_components(
        self,
        attrs: list[str],
        report: UpdateReport | None = None,
    ) -> UpdateReport:
        """Poll ``attrs``, reusing values already read during ``_async_setup``."""
        if report is None:
            report = UpdateReport()

        seeded = [attr for attr in attrs if attr in self._seeded_attrs]
        to_poll = [attr for attr in attrs if attr not in self._seeded_attrs]

        for attr in seeded:
            self._seeded_attrs.discard(attr)
            report.updated.add(attr)

        if to_poll:
            await self.async_poll(to_poll, report)

        for attr in seeded:
            component: Component = getattr(self, attr)
            component.notify()

        return report

    async def async_update_readings(
        self,
        report: UpdateReport | None = None,
    ) -> UpdateReport:
        """Refresh input registers (measured values)."""
        await self.async_ensure_setup()
        return await self._async_poll_components(self._input_attrs, report)

    async def async_update_settings(
        self,
        report: UpdateReport | None = None,
    ) -> UpdateReport:
        """Refresh holding registers (configuration values)."""
        await self.async_ensure_setup()
        return await self._async_poll_components(self._config_attrs, report)

    async def async_update(self) -> UpdateReport:
        """Refresh all active readings and settings."""
        report = await self.async_update_readings()
        return await self.async_update_settings(report)
