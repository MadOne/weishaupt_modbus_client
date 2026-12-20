"""Command-line interface for querying a Weishaupt device."""

import argparse
import asyncio

from modbus_connection import ModbusError, ModbusUnit
from modbus_connection.cli_helper import (
    add_connection_args,
    connect_from_args,
    print_component,
)

from .model.device import Weishaupt


class TracingUnit:
    """Wrap a ModbusUnit and trace input/holding register reads."""

    def __init__(self, unit: ModbusUnit) -> None:
        """Initialize the tracing wrapper."""
        self._unit = unit

    async def read_input_registers(
        self,
        address: int,
        count: int,
    ) -> list[int]:
        """Read input registers."""
        print(f"READ input: {address} +{count}")
        result = await self._unit.read_input_registers(address, count)
        print(f"  -> {result}")
        return result

    async def read_holding_registers(
        self,
        address: int,
        count: int,
    ) -> list[int]:
        """Read holding registers."""
        print(f"READ holding: {address} +{count}")
        result = await self._unit.read_holding_registers(address, count)
        print(f"  -> {result}")
        return result


async def main() -> int:
    """Connect to a Weishaupt device and print system values."""
    parser = argparse.ArgumentParser(
        description="Query a Weishaupt device and print system values."
    )
    add_connection_args(parser)
    parser.add_argument(
        "--unit",
        type=int,
        default=1,
        help="Modbus unit id",
    )

    args = parser.parse_args()

    try:
        conn = await connect_from_args(args)
    except ModbusError as err:
        print(f"Could not connect: {err}")
        return 1

    try:
        device = Weishaupt(
            TracingUnit(conn.for_unit(args.unit)),
            ("system",),
        )
        await device.async_update()

        print_component(device.system_input)
        print_component(device.system_config)

    finally:
        await conn.close()

    return 0


def cli() -> None:
    """Run the CLI entry point."""
    raise SystemExit(asyncio.run(main()))


if __name__ == "__main__":
    cli()
