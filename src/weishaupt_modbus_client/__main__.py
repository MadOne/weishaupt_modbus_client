"""Command-line interface for querying a Weishaupt device."""

import argparse
import asyncio
from collections.abc import Sequence

from modbus_connection import ModbusError, ModbusUnit
from modbus_connection.cli_helper import (
    CountingUnit,
    add_connection_args,
    connect_from_args,
    print_component,
)

from .model import SUBSYSTEMS, PumpLayout, Weishaupt


class TracingUnit(CountingUnit):
    """Wrap a ModbusUnit and trace input/holding register reads."""

    async def read_input_registers(
        self,
        address: int,
        count: int,
    ) -> list[int]:
        """Read input registers and print the raw trace."""
        print(f"READ input: {address} +{count}")
        result = await super().read_input_registers(address, count)
        print(f"  -> {result}")
        return result

    async def read_holding_registers(
        self,
        address: int,
        count: int,
    ) -> list[int]:
        """Read holding registers and print the raw trace."""
        print(f"READ holding: {address} +{count}")
        result = await super().read_holding_registers(address, count)
        print(f"  -> {result}")
        return result


def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Query a Weishaupt device and print diagnostic register values."
    )
    add_connection_args(parser)
    parser.add_argument(
        "--unit",
        type=int,
        default=1,
        help="Modbus unit id",
    )
    parser.add_argument(
        "--subsystems",
        nargs="+",
        choices=[*SUBSYSTEMS, "all"],
        default=["system"],
        help="Subsystems to query, or 'all' for every subsystem",
    )
    parser.add_argument(
        "--pump-layout",
        type=PumpLayout,
        choices=list(PumpLayout),
        default=PumpLayout.STANDARD,
        help="Heat pump register layout",
    )
    parser.add_argument(
        "--trace",
        action="store_true",
        default=False,
        help="Print every Modbus input/holding register read",
    )
    return parser


async def main(argv: Sequence[str] | None = None) -> int:
    """Connect to a Weishaupt device and print active component values."""
    args = _build_parser().parse_args(argv)
    readings: tuple[str, ...] = (
        SUBSYSTEMS if "all" in args.subsystems else tuple(args.subsystems)
    )

    try:
        conn = await connect_from_args(args)
    except ModbusError as err:
        print(f"Could not connect: {err}")
        return 1

    try:
        unit: ModbusUnit = conn.for_unit(args.unit)
        if args.trace:
            unit = TracingUnit(unit)

        device = Weishaupt(
            unit,
            readings,
            pump_layout=args.pump_layout,
        )
        try:
            report = await device.async_update()
        except ModbusError as err:
            print(f"Could not read device: {err}")
            return 1

        for attr in device.active_components:
            print_component(getattr(device, attr), title=attr)

        if report.failed:
            for name, error in sorted(report.failed.items()):
                print(f"FAILED {name}: {error}")
            if not report.updated:
                return 1
    finally:
        await conn.close()

    return 0


def cli() -> None:
    """Run the CLI entry point."""
    raise SystemExit(asyncio.run(main()))


if __name__ == "__main__":
    cli()
