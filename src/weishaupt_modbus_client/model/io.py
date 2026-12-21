"""Weishaupt IO register models."""

from typing import override

from modbus_connection.exceptions import (
    GatewayPathUnavailableError,
    IllegalDataAddressError,
    IllegalDataValueError,
    IllegalFunctionError,
)
from modbus_connection.model import integer

from .component import WeishauptComponent

_ILLEGAL_REGISTER = (
    IllegalDataAddressError,
    IllegalDataValueError,
    IllegalFunctionError,
)


class IOInput(WeishauptComponent):
    """Weishaupt IO input registers."""

    register_space = "input"

    sg_ready_1 = integer(35101, signed=False)
    """SG-Ready input 1."""

    sg_ready_2 = integer(35102, signed=False)
    """SG-Ready input 2."""

    output_h1_2 = integer(35103, signed=False)
    """H1.2 output status."""

    output_h1_3 = integer(35104, signed=False)
    """H1.3 output status."""

    output_h1_4 = integer(35105, signed=False)
    """H1.4 output status."""

    output_h1_5 = integer(35106, signed=False)
    """H1.5 output status."""

    input_de1 = integer(35107, signed=False)
    """DE1 input status."""

    input_de2 = integer(35108, signed=False)
    """DE2 input status."""

    pending_inputs: frozenset[str] = frozenset()

    async def async_probe_gateway(self) -> bool:
        """Isolate a rejected IO block and defer ambiguous paths for one poll."""
        # Consume the one confirmation attempt even if a second path now fails.
        # A failed report must not initiate another scan on every later poll.
        confirming = self.pending_inputs
        self.pending_inputs = frozenset()
        values: dict[str, int] = {}
        pending: set[str] = set()
        for name, field in self.resolved_fields.items():
            try:
                # All IO inputs are unsigned, unscaled, single-word registers.
                (value,) = await self.modbus_unit.read_input_registers(field.address, 1)
            except GatewayPathUnavailableError:
                if not confirming:
                    pending.add(name)
                elif name not in confirming:
                    # A new failure on a previously healthy input is a poll error.
                    raise
            except _ILLEGAL_REGISTER:
                continue
            else:
                values[name] = value

        if not values:
            return False
        if len(values) == len(self.resolved_fields):
            # Only the block was rejected. Keep the usual single-read fallback.
            self.max_span = 1
        self.pending_inputs = frozenset(pending)
        self.restrict_fields(values.keys() | pending)
        self._values.clear()
        self._values.update(values)
        return True

    @override
    async def async_update(self, *, notify: bool = True) -> None:
        """Use the next normal read as confirmation before pruning a path."""
        if not self.pending_inputs:
            await super().async_update(notify=notify)
            return

        try:
            await super().async_update(notify=False)
        except (GatewayPathUnavailableError, *_ILLEGAL_REGISTER):
            if not await self.async_probe_gateway():
                raise
        else:
            self.pending_inputs = frozenset()
        if notify:
            self.notify()


class IOConfig(WeishauptComponent):
    """Weishaupt IO configuration registers."""

    register_space = "holding"

    sg_ready_1 = integer(
        45101,
        signed=False,
        writable=True,
    )
    """SG-Ready input 1 configuration."""

    sg_ready_2 = integer(
        45102,
        signed=False,
        writable=True,
    )
    """SG-Ready input 2 configuration."""

    output_h1_2 = integer(
        45103,
        signed=False,
        writable=True,
    )
    """H1.2 output configuration."""

    output_h1_3 = integer(
        45104,
        signed=False,
        writable=True,
    )
    """H1.3 output configuration."""

    output_h1_4 = integer(
        45105,
        signed=False,
        writable=True,
    )
    """H1.4 output configuration."""

    output_h1_5 = integer(
        45106,
        signed=False,
        writable=True,
    )
    """H1.5 output configuration."""

    input_de1 = integer(
        45107,
        signed=False,
        writable=True,
    )
    """DE1 input configuration."""

    input_de2 = integer(
        45108,
        signed=False,
        writable=True,
    )
    """DE2 input configuration."""
