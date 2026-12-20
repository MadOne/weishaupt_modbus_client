"""Weishaupt Modbus device and register models."""

from .component import WeishauptComponent
from .device import (
    HEATING_CIRCUIT_COUNT,
    HEATING_CIRCUIT_STRIDE,
    SUBSYSTEMS,
    Weishaupt,
)
from .domestic_hot_water import DomesticHotWaterConfig, DomesticHotWaterInput
from .enums import (
    DomesticHotWaterConfiguration,
    ElectricHeater1Configuration,
    ElectricHeater2Configuration,
    HeatingCircuitConfiguration,
    HeatingCircuitDemand,
    HeatingCircuitOperation,
    HeatPumpConfiguration,
    HeatPumpFault,
    HeatPumpOperation,
    HeatPumpRestMode,
    SecondHeatSourceConfiguration,
    SecondHeatSourceStatus,
    SysError,
    SysErrorFree,
    SysOperatingDisplay,
    SysOperatingMode,
)
from .heat_pump import HeatPumpConfig, HeatPumpInput, PumpLayout, WsbPumpSettings
from .heating_circuit import HeatingCircuitConfig, HeatingCircuitInput
from .io import IOConfig, IOInput
from .second_heat_source import SecondHeatSourceConfig, SecondHeatSourceInput
from .stats import StatisticsInput
from .system import SystemConfig, SystemStatus

__all__ = [
    "HEATING_CIRCUIT_COUNT",
    "HEATING_CIRCUIT_STRIDE",
    "SUBSYSTEMS",
    "DomesticHotWaterConfig",
    "DomesticHotWaterConfiguration",
    "DomesticHotWaterInput",
    "ElectricHeater1Configuration",
    "ElectricHeater2Configuration",
    "HeatPumpConfig",
    "HeatPumpConfiguration",
    "HeatPumpFault",
    "HeatPumpInput",
    "HeatPumpOperation",
    "HeatPumpRestMode",
    "HeatingCircuitConfig",
    "HeatingCircuitConfiguration",
    "HeatingCircuitDemand",
    "HeatingCircuitInput",
    "HeatingCircuitOperation",
    "IOConfig",
    "IOInput",
    "PumpLayout",
    "SecondHeatSourceConfig",
    "SecondHeatSourceConfiguration",
    "SecondHeatSourceInput",
    "SecondHeatSourceStatus",
    "StatisticsInput",
    "SysError",
    "SysErrorFree",
    "SysOperatingDisplay",
    "SysOperatingMode",
    "SystemConfig",
    "SystemStatus",
    "Weishaupt",
    "WeishauptComponent",
    "WsbPumpSettings",
]
