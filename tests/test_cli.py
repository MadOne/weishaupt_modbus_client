"""Tests for the Weishaupt diagnostic CLI."""

import argparse

from modbus_connection import ModbusConnectionError, ModbusUnit
from modbus_connection.exceptions import ModbusTimeoutError
from modbus_connection.mock import MockModbusConnection
from modbus_connection.model import UpdateReport
import pytest

from weishaupt_modbus_client import SUBSYSTEMS, PumpLayout, Weishaupt
from weishaupt_modbus_client.__main__ import TracingUnit, _build_parser, cli, main


class TrackingMockConnection(MockModbusConnection):
    """MockModbusConnection that tracks close() calls."""

    def __init__(self) -> None:
        """Initialize the connection tracker."""
        super().__init__()
        self.closed = False

    async def close(self) -> None:
        """Record closure and delegate to MockModbusConnection."""
        self.closed = True
        await super().close()


def test_cli_parser_defaults_and_options() -> None:
    """CLI parser exposes --subsystems, --pump-layout, and --trace with expected defaults."""
    parser = _build_parser()

    default_args = parser.parse_args(["192.0.2.1"])
    assert default_args.subsystems == ["system"]
    assert default_args.pump_layout is PumpLayout.STANDARD
    assert default_args.trace is False
    assert default_args.unit == 1

    custom_args = parser.parse_args(
        [
            "192.0.2.1",
            "--unit",
            "2",
            "--subsystems",
            "all",
            "--pump-layout",
            "wsb_43103",
            "--trace",
        ]
    )
    assert custom_args.unit == 2
    assert custom_args.subsystems == ["all"]
    assert custom_args.pump_layout is PumpLayout.WSB_43103
    assert custom_args.trace is True


async def test_cli_subsystems_all_and_no_trace(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Passing --subsystems all queries every subsystem without trace output by default."""
    conn = TrackingMockConnection()

    async def fake_connect(_args: argparse.Namespace) -> TrackingMockConnection:
        return conn

    monkeypatch.setattr(
        "weishaupt_modbus_client.__main__.connect_from_args", fake_connect
    )

    exit_code = await main(["192.0.2.1", "--subsystems", "all"])

    assert exit_code == 0
    assert conn.closed is True
    out = capsys.readouterr().out
    assert "READ input:" not in out
    assert "READ holding:" not in out
    for subsystem in SUBSYSTEMS:
        assert f"{subsystem}_input" in out


async def test_cli_trace_and_pump_layout(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Passing --trace wraps the unit in TracingUnit and --pump-layout selects WSB layout."""
    conn = TrackingMockConnection()

    async def fake_connect(_args: argparse.Namespace) -> TrackingMockConnection:
        return conn

    monkeypatch.setattr(
        "weishaupt_modbus_client.__main__.connect_from_args", fake_connect
    )

    exit_code = await main(
        [
            "192.0.2.1",
            "--subsystems",
            "heat_pump",
            "--pump-layout",
            "wsb_43103",
            "--trace",
        ]
    )

    assert exit_code == 0
    assert conn.closed is True
    out = capsys.readouterr().out
    assert "READ input:" in out
    assert "READ holding:" in out
    assert "heat_pump_input" in out
    assert "wsb_pump_settings" in out
    assert "heat_pump_config" not in out


async def test_cli_connect_error_returns_one(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Connection failures print a clear message and exit with status 1."""

    async def fail_connect(_args: argparse.Namespace) -> TrackingMockConnection:
        raise ModbusConnectionError("host unreachable")

    monkeypatch.setattr(
        "weishaupt_modbus_client.__main__.connect_from_args", fail_connect
    )

    exit_code = await main(["192.0.2.1"])

    assert exit_code == 1
    assert "Could not connect: host unreachable" in capsys.readouterr().out


async def test_cli_update_modbus_error_returns_one(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """ModbusError during async_update prints a clear error, closes connection, and returns 1."""
    conn = TrackingMockConnection()

    async def fake_connect(_args: argparse.Namespace) -> TrackingMockConnection:
        return conn

    async def fail_update(_self: Weishaupt) -> UpdateReport:
        raise ModbusTimeoutError("timed out")

    monkeypatch.setattr(
        "weishaupt_modbus_client.__main__.connect_from_args", fake_connect
    )
    monkeypatch.setattr(Weishaupt, "async_update", fail_update)

    exit_code = await main(["192.0.2.1"])

    assert exit_code == 1
    assert conn.closed is True
    assert "Could not read device: timed out" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("updated", "expected_exit_code"),
    [
        pytest.param({"system_input"}, 0, id="partial_success"),
        pytest.param(set(), 1, id="total_failure"),
    ],
)
async def test_cli_failed_report_handling(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    updated: set[str],
    expected_exit_code: int,
) -> None:
    """Failed components are printed; exit code is 0 on partial success and 1 on total failure."""
    conn = TrackingMockConnection()

    async def fake_connect(_args: argparse.Namespace) -> TrackingMockConnection:
        return conn

    async def partial_update(_self: Weishaupt) -> UpdateReport:
        return UpdateReport(
            updated=updated,
            failed={"system_config": ModbusTimeoutError("holding timeout")},
        )

    monkeypatch.setattr(
        "weishaupt_modbus_client.__main__.connect_from_args", fake_connect
    )
    monkeypatch.setattr(Weishaupt, "async_update", partial_update)

    exit_code = await main(["192.0.2.1"])

    assert exit_code == expected_exit_code
    assert conn.closed is True
    out = capsys.readouterr().out
    assert "FAILED system_config: holding timeout" in out


def test_tracing_unit_satisfies_modbus_unit_protocol() -> None:
    """TracingUnit proxies the full ModbusUnit protocol."""
    unit = TracingUnit(MockModbusConnection().for_unit(1))
    assert isinstance(unit, ModbusUnit)


def test_cli_entry_point_exits_with_main_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """cli() runs main() and exits with its return code."""

    async def fake_main() -> int:
        return 0

    monkeypatch.setattr("weishaupt_modbus_client.__main__.main", fake_main)

    with pytest.raises(SystemExit) as exc_info:
        cli()

    assert exc_info.value.code == 0
