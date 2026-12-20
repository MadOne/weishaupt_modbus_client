"""Tests for derived properties on Weishaupt register models."""

import pytest

from weishaupt_modbus_client import HeatPumpInput, StatisticsInput, Weishaupt

from .fake_unit import FakeModbusUnit


class StaticUnit(FakeModbusUnit):
    """Synthetic Modbus unit returning configured register values."""

    def __init__(self, registers: dict[int, int] | None = None) -> None:
        """Initialize the register map."""
        super().__init__()
        self.registers = registers or {}

    async def read_holding_registers(self, address: int, count: int) -> list[int]:
        """Return configured holding-register values."""
        return [
            self.registers.get(register, 0)
            for register in range(address, address + count)
        ]

    async def read_input_registers(self, address: int, count: int) -> list[int]:
        """Return configured input-register values."""
        return [
            self.registers.get(register, 0)
            for register in range(address, address + count)
        ]


@pytest.mark.parametrize(
    ("flow_raw", "return_raw", "expected"),
    [
        pytest.param(352, 301, 5.1, id="positive_rounding"),
        pytest.param(301, 352, -5.1, id="negative_spread"),
        pytest.param(301, 301, 0.0, id="zero_spread"),
        pytest.param(0x8000, 301, None, id="missing_flow"),
        pytest.param(352, 0x8000, None, id="missing_return"),
        pytest.param(0x8000, 0x8000, None, id="missing_both"),
    ],
)
async def test_heat_pump_temperature_spread(
    flow_raw: int,
    return_raw: int,
    expected: float | None,
) -> None:
    """Temperature spread rounds to 0.1 °C and handles missing readings."""
    device = Weishaupt(
        StaticUnit(
            {
                HeatPumpInput.precise_flow_temperature.address: flow_raw,
                HeatPumpInput.return_temperature.address: return_raw,
            }
        ),
        ("heat_pump",),
    )
    await device.async_update()

    assert device.heat_pump_input.temperature_spread == expected


def test_heat_pump_temperature_spread_before_update() -> None:
    """Temperature spread is None before registers have been read."""
    device = Weishaupt(StaticUnit(), ("heat_pump",))
    assert device.heat_pump_input.temperature_spread is None


@pytest.mark.parametrize(
    ("total_energy", "electric_energy", "expected"),
    [
        pytest.param(120, 30, 4.0, id="positive"),
        pytest.param(0, 30, 0.0, id="zero_total_positive_electric"),
        pytest.param(None, 30, None, id="none_total"),
        pytest.param(120, None, None, id="none_electric"),
        pytest.param(None, None, None, id="none_both"),
        pytest.param(120, 0, None, id="zero_electric"),
        pytest.param(0, 0, None, id="zero_both"),
        pytest.param(120, -30, None, id="negative_electric"),
        pytest.param(-120, 30, None, id="negative_total"),
        pytest.param(-120, -30, None, id="negative_both"),
    ],
)
def test_statistics_cop_helper(
    total_energy: int | None,
    electric_energy: int | None,
    expected: float | None,
) -> None:
    """COP helper rejects None and non-positive denominators or negative totals."""
    result = StatisticsInput._cop(total_energy, electric_energy)
    assert result == expected


async def test_statistics_cop_period_properties() -> None:
    """Each COP property reads from its matching period's energy registers."""
    device = Weishaupt(
        StaticUnit(
            {
                StatisticsInput.total_energy_today.address: 120,
                StatisticsInput.electric_energy_today.address: 30,
                StatisticsInput.total_energy_yesterday.address: 90,
                StatisticsInput.electric_energy_yesterday.address: 20,
                StatisticsInput.total_energy_month.address: 0,
                StatisticsInput.electric_energy_month.address: 25,
                StatisticsInput.total_energy_year.address: 1000,
                StatisticsInput.electric_energy_year.address: 200,
            }
        ),
        ("statistics",),
    )
    await device.async_update()

    stats = device.statistics_input
    assert stats.daily_cop == 4.0
    assert stats.yesterday_cop == 4.5
    assert stats.monthly_cop == 0.0
    assert stats.yearly_cop == 5.0


async def test_statistics_cop_period_properties_missing_and_zero_electric() -> None:
    """Period COP properties return None before update and when electric energy is 0."""
    device = Weishaupt(
        StaticUnit(
            {
                StatisticsInput.total_energy_today.address: 120,
                StatisticsInput.electric_energy_today.address: 0,
                StatisticsInput.total_energy_yesterday.address: 90,
                StatisticsInput.electric_energy_yesterday.address: 0,
                StatisticsInput.total_energy_month.address: 600,
                StatisticsInput.electric_energy_month.address: 0,
                StatisticsInput.total_energy_year.address: 1000,
                StatisticsInput.electric_energy_year.address: 0,
            }
        ),
        ("statistics",),
    )
    stats = device.statistics_input

    assert stats.daily_cop is None
    assert stats.yesterday_cop is None
    assert stats.monthly_cop is None
    assert stats.yearly_cop is None

    await device.async_update()

    assert stats.daily_cop is None
    assert stats.yesterday_cop is None
    assert stats.monthly_cop is None
    assert stats.yearly_cop is None
