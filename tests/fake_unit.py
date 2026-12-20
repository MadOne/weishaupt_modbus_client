"""Shared ModbusUnit base class for test doubles."""

from modbus_connection.mock import MockModbusConnection, MockModbusUnit


class FakeModbusUnit(MockModbusUnit):
    """Standalone MockModbusUnit satisfying the full ModbusUnit protocol."""

    def __init__(self) -> None:
        """Initialize an in-memory ModbusUnit."""
        super().__init__(MockModbusConnection(), 1)
