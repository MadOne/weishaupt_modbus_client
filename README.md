# Weishaupt Modbus Client

Async Python client and Modbus register models for Weishaupt WBB/WSB heat pumps, built on [`modbus-connection`](https://github.com/home-assistant-libs/modbus-connection).

## Installation

```bash
pip install weishaupt-modbus-client
```

To use the CLI directly without an external Modbus backend, install with a backend extra:

```bash
pip install "weishaupt-modbus-client[pymodbus]"
```

## Usage

```python
import asyncio
from modbus_connection import ModbusConnection, ModbusTcpParams
from weishaupt_modbus_client import Weishaupt


async def main() -> None:
    conn = ModbusConnection(ModbusTcpParams(host="192.168.1.50", port=502))
    await conn.connect()
    try:
        device = Weishaupt(conn.for_unit(1), ("system", "heat_pump"))
        await device.async_update()
        print("Outside temp:", device.system_input.outside_temperature)
        print("Flow temp:", device.heat_pump_input.flow_temperature)
    finally:
        await conn.close()


asyncio.run(main())
```

## CLI

```bash
python -m weishaupt_modbus_client --host 192.168.1.50 --port 502 --unit 1
```

## Development

```bash
uv pip install -e ".[dev]"
pytest
ruff check src tests
ruff format --check src tests
mypy src tests
```
