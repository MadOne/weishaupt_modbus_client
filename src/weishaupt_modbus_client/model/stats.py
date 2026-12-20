"""Weishaupt statistics register models."""

from modbus_connection.model import integer

from .component import WeishauptComponent


class StatisticsInput(WeishauptComponent):
    """Weishaupt statistics input registers."""

    register_space = "input"

    total_energy_today = integer(36101, signed=False, unit="kWh")
    total_energy_yesterday = integer(36102, signed=False, unit="kWh")
    total_energy_month = integer(36103, signed=False, unit="kWh")
    total_energy_year = integer(36104, signed=False, unit="kWh")

    heating_energy_today = integer(36201, signed=False, unit="kWh")
    heating_energy_yesterday = integer(36202, signed=False, unit="kWh")
    heating_energy_month = integer(36203, signed=False, unit="kWh")
    heating_energy_year = integer(36204, signed=False, unit="kWh")

    hot_water_energy_today = integer(36301, signed=False, unit="kWh")
    hot_water_energy_yesterday = integer(36302, signed=False, unit="kWh")
    hot_water_energy_month = integer(36303, signed=False, unit="kWh")
    hot_water_energy_year = integer(36304, signed=False, unit="kWh")

    cooling_energy_today = integer(36401, signed=False, unit="kWh")
    cooling_energy_yesterday = integer(36402, signed=False, unit="kWh")
    cooling_energy_month = integer(36403, signed=False, unit="kWh")
    cooling_energy_year = integer(36404, signed=False, unit="kWh")

    defrost_energy_today = integer(36501, signed=False, unit="kWh")
    defrost_energy_yesterday = integer(36502, signed=False, unit="kWh")
    defrost_energy_month = integer(36503, signed=False, unit="kWh")
    defrost_energy_year = integer(36504, signed=False, unit="kWh")

    total_energy_2_today = integer(36601, signed=False, unit="kWh")
    total_energy_2_yesterday = integer(36602, signed=False, unit="kWh")
    total_energy_2_month = integer(36603, signed=False, unit="kWh")
    total_energy_2_year = integer(36604, signed=False, unit="kWh")

    electric_energy_today = integer(36701, signed=False, unit="kWh")
    electric_energy_yesterday = integer(36702, signed=False, unit="kWh")
    electric_energy_month = integer(36703, signed=False, unit="kWh")
    electric_energy_year = integer(36704, signed=False, unit="kWh")

    # Undocumented in Weishaupt WWP 83807301; causes an extra Modbus read.
    # register_36801 = integer(36801)

    @staticmethod
    def _cop(
        total_energy: int | None,
        electric_energy: int | None,
    ) -> float | None:
        """Calculate the coefficient of performance."""
        if (
            total_energy is None
            or electric_energy is None
            or total_energy < 0
            or electric_energy <= 0
        ):
            return None

        return total_energy / electric_energy

    @property
    def daily_cop(self) -> float | None:
        """Return today's coefficient of performance."""
        return self._cop(
            self.total_energy_today,
            self.electric_energy_today,
        )

    @property
    def yesterday_cop(self) -> float | None:
        """Return yesterday's coefficient of performance."""
        return self._cop(
            self.total_energy_yesterday,
            self.electric_energy_yesterday,
        )

    @property
    def monthly_cop(self) -> float | None:
        """Return this month's coefficient of performance."""
        return self._cop(
            self.total_energy_month,
            self.electric_energy_month,
        )

    @property
    def yearly_cop(self) -> float | None:
        """Return this year's coefficient of performance."""
        return self._cop(
            self.total_energy_year,
            self.electric_energy_year,
        )
