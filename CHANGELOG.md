# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.3] - 2026-12-22

### Fixed
- Probed component fields individually (`count = 1`) during `_async_setup()` before verifying multi-register block reads (`max_span = 5`), preventing Weishaupt WEM/WSB controllers from returning Modbus exception code `10` or code `6` (`ServerDeviceBusyError`, which stalls `tmodbus` retries for 60 s per block) on multi-register blocks spanning unsupported registers such as `IOInput` (`35105`–`35106`) and `IOConfig` (`45105`–`45106`).
- Treated `ServerDeviceBusyError` (code `6`) on multi-register verification reads (`count > 1`) as a trigger to fall back to single-register reads (`max_span = 1`) while still propagating single-register busy errors.

## [0.1.2] - 2026-12-20

### Fixed
- Handled Modbus exception code `10` (`GatewayPathUnavailableError`) during `_probe_component()` so unsupported registers or subsystems behind Weishaupt WEM gateways (such as `IOInput` at `35101`) are cleanly dropped or disabled—or fall back to single-register reads (`max_span = 1`)—without aborting device setup.
- Guarded `_async_setup()` against total gateway outages: if every component fails with `GatewayPathUnavailableError`, the error is re-raised with all component fields intact so callers can retry cleanly once the gateway recovers.

## [0.1.1] - 2026-12-20

### Added
- Exported `SUBSYSTEMS` constant and `SysErrorFree` (`IntEnum`) from `weishaupt_modbus_client` and `weishaupt_modbus_client.model`.
- Added public device introspection API on `Weishaupt`: `readings`, `active_input_components`, `active_config_components`, `active_components`, `is_component_active()`, and `supported_fields()`.
- Upgraded diagnostic CLI (`weishaupt-modbus-client`) with `--subsystems` (including `all`), `--pump-layout`, opt-in `--trace`, active-component dumps, and structured error/failed-report handling.
- Added comprehensive tests reaching 100% statement coverage and enforced a 95% minimum coverage gate via `pytest-cov`.

### Changed
- Converted `PumpLayout` to `StrEnum` and typed optional `Weishaupt.heat_pump_config` (`HeatPumpConfig | None`) and `Weishaupt.wsb_pump_settings` (`WsbPumpSettings | None`).
- Typed `Weishaupt.__init__` `unit` parameter as `ModbusUnit` instead of `Any`.
- Deduplicated `readings` in `Weishaupt.__init__` while preserving caller order.
- Eliminated the startup double-poll by reusing values probed during `_async_setup()` for the initial update while still notifying listeners.
- Updated `SystemStatus.error_free` (`30005`) to decode to `SysErrorFree` (`IntEnum`) and explicitly declared `register_space = "holding"` on all holding-register config components.
- Commented out undocumented registers `HeatingCircuitInput.register_31106` and `StatisticsInput.register_36801` to avoid extra Modbus reads.
- Aligned `ruff` and `mypy` settings in `pyproject.toml` with Home Assistant Core standards.

### Fixed
- Fixed signedness (`signed=False`) and units (`kWh`, `h`, `W`, unitless switch cycles) on unsigned counter, energy, and power registers.
- Fixed `WeishauptComponent.max_gap` (`0` -> `1`) so strictly contiguous registers merge up to `max_span = 5` with zero gap bridging.
- Rounded `HeatPumpInput.temperature_spread` to 1 decimal place to avoid IEEE 754 floating-point precision artifacts.
- Guarded `StatisticsInput._cop` against negative `total_energy` and non-positive `electric_energy`.
- Hardened `_probe_component()` to handle `IllegalDataValueError` (code 3) and fall back to single-register reads (`max_span = 1`) with a termination guard when a controller rejects multi-register blocks whose individual registers are readable.

## [0.1.0] - 2026-12-20

### Added
- Initial standalone `weishaupt-modbus-client` package extracted for Weishaupt WBB/WSB heat pumps.

[0.1.3]: https://github.com/MadOne/weishaupt_modbus_client/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/MadOne/weishaupt_modbus_client/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/MadOne/weishaupt_modbus_client/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/MadOne/weishaupt_modbus_client/releases/tag/v0.1.0
