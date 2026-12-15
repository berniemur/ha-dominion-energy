"""Data coordinator for Dominion Energy (Unofficial).

Every UPDATE_INTERVAL it:
  1. Reads the bill forecast (last bill, current period usage) for the sensors.
  2. Downloads 30-minute usage, groups it into hours, and writes it to Home
     Assistant's long-term statistics as an external statistic that the
     Energy dashboard can use.

Each run re-downloads the last REFETCH_DAYS days and rewrites those hours, so
data that Dominion posts late is filled in and the running total stays right.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import logging

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from dompower import (
    AuthenticationError,
    BillForecast,
    DompowerClient,
    DompowerError,
    IntervalUsageData,
)

from . import tou
from .const import (
    CONF_ACCOUNT_NUMBER,
    CONF_METER_NUMBER,
    DOMAIN,
    FETCH_CHUNK_DAYS,
    INITIAL_HISTORY_DAYS,
    REFETCH_DAYS,
    UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

type DominionConfigEntry = ConfigEntry[DominionCoordinator]


@dataclass
class DominionData:
    """Data shown by the sensors."""

    forecast: BillForecast | None
    latest_usage_hour: datetime | None


def is_auth_error(err: BaseException) -> bool:
    """True if Dominion rejected the sign-in.

    dompower sometimes wraps an expired sign-in in CannotConnectError, so
    look at the underlying cause too.
    """
    seen = 0
    cur: BaseException | None = err
    while cur is not None and seen < 5:
        if isinstance(cur, AuthenticationError):
            return True
        if "authentication required" in str(cur).lower():
            return True
        cur = cur.__cause__ or cur.__context__
        seen += 1
    return False


def _ts_to_datetime(value: float | datetime) -> datetime:
    """Recorder rows give 'start' as a UTC timestamp (or a datetime on old versions)."""
    if isinstance(value, datetime):
        return dt_util.as_utc(value)
    return dt_util.utc_from_timestamp(value)


class DominionCoordinator(DataUpdateCoordinator[DominionData]):
    """Fetch Dominion data and keep the energy statistic up to date."""

    config_entry: DominionConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: DominionConfigEntry,
        client: DompowerClient,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client
        self.account_number: str = entry.data[CONF_ACCOUNT_NUMBER]
        self.meter_number: str = entry.data[CONF_METER_NUMBER]
        self.statistic_id = f"{DOMAIN}:{self.account_number.lower()}_energy_consumption"
        self.cost_statistic_id = f"{DOMAIN}:{self.account_number.lower()}_energy_cost"
        self._latest_usage_hour: datetime | None = None
        # Whether the account was on the Off-Peak Plan when the entry loaded;
        # the time-of-use sensors are only created for those accounts.
        self.tou_at_setup: bool | None = None

    @property
    def tou_prices(self) -> dict[str, float]:
        """Off-Peak Plan prices: Dominion's defaults plus any user overrides."""
        prices = dict(tou.DEFAULT_PRICES)
        for key in prices:
            value = self.config_entry.options.get(key)
            if value is not None:
                prices[key] = float(value)
        return prices

    async def _async_update_data(self) -> DominionData:
        """Fetch new data from Dominion."""
        forecast: BillForecast | None = None
        try:
            forecast = await self.client.async_get_bill_forecast(self.account_number)
        except DompowerError as err:
            if is_auth_error(err):
                raise ConfigEntryAuthFailed(
                    "Dominion sign-in expired; please sign in again"
                ) from err
            # The bill forecast is a nice-to-have; keep going without it.
            _LOGGER.warning("Could not read the Dominion bill forecast: %s", err)

        try:
            await self._async_import_statistics(forecast)
        except DompowerError as err:
            if is_auth_error(err):
                raise ConfigEntryAuthFailed(
                    "Dominion sign-in expired; please sign in again"
                ) from err
            raise UpdateFailed(f"Could not download Dominion usage: {err}") from err

        if forecast is not None:
            if self.tou_at_setup is None:
                if self.data is None:
                    # First refresh during setup: decide which sensors to add.
                    self.tou_at_setup = forecast.is_tou
                elif forecast.is_tou:
                    # The plan was unknown at setup and turns out to be TOU.
                    self.hass.config_entries.async_schedule_reload(
                        self.config_entry.entry_id
                    )
            elif forecast.is_tou != self.tou_at_setup:
                _LOGGER.info("Dominion rate plan changed; reloading to update sensors")
                self.hass.config_entries.async_schedule_reload(
                    self.config_entry.entry_id
                )

        return DominionData(forecast=forecast, latest_usage_hour=self._latest_usage_hour)

    async def _async_fetch_usage(
        self, start_day: date, end_day: date
    ) -> list[IntervalUsageData]:
        """Download 30-minute usage between two dates (inclusive), in chunks."""
        usage: list[IntervalUsageData] = []
        chunk_start = start_day
        while chunk_start <= end_day:
            chunk_end = min(chunk_start + timedelta(days=FETCH_CHUNK_DAYS - 1), end_day)
            _LOGGER.debug("Downloading Dominion usage %s to %s", chunk_start, chunk_end)
            usage.extend(
                await self.client.async_get_interval_usage(
                    account_number=self.account_number,
                    meter_number=self.meter_number,
                    start_date=chunk_start,
                    end_date=chunk_end,
                )
            )
            chunk_start = chunk_end + timedelta(days=1)
            if chunk_start <= end_day:
                # Be polite: Dominion's rate limits are not documented.
                await asyncio.sleep(2)
        return usage

    async def _async_sum_before(self, statistic_id: str, window_start: datetime) -> float:
        """Running total of a statistic just before window_start."""
        rows = (
            await get_instance(self.hass).async_add_executor_job(
                statistics_during_period,
                self.hass,
                window_start - timedelta(days=60),
                window_start,
                {statistic_id},
                "hour",
                None,
                {"sum"},
            )
        ).get(statistic_id) or []
        return float(rows[-1].get("sum") or 0.0) if rows else 0.0

    async def _async_stored_hourly_use(
        self, start: datetime, end: datetime
    ) -> dict[datetime, float]:
        """Hourly kWh already saved in the consumption statistic."""
        if start >= end:
            return {}
        rows = (
            await get_instance(self.hass).async_add_executor_job(
                statistics_during_period,
                self.hass,
                start,
                end,
                {self.statistic_id},
                "hour",
                None,
                {"state"},
            )
        ).get(self.statistic_id) or []
        return {
            _ts_to_datetime(row["start"]): float(row.get("state") or 0.0)
            for row in rows
        }

    @staticmethod
    def _local_midnight_utc(day: date) -> datetime:
        return dt_util.as_utc(
            datetime.combine(day, time(0), tzinfo=dt_util.DEFAULT_TIME_ZONE)
        )

    async def _async_import_statistics(self, forecast: BillForecast | None) -> None:
        """Download recent usage and write hourly energy and cost statistics.

        Cost: every hour inside the last bill's period is priced at that bill's
        own average (charges / kWh), so those hours add up exactly to the bill.
        Hours after it are an estimate at the same average until the next bill
        arrives, when they are re-priced to match that bill. Each update
        re-prices from the start of the last bill's period, so every billing
        period is corrected once its bill is issued.
        """
        recorder = get_instance(self.hass)
        today = dt_util.now().date()

        rate = forecast.derived_rate if forecast else None
        bill = forecast.last_bill if forecast else None
        bill_start = bill.period_start if bill and rate is not None else None
        bill_end = bill.period_end if bill and rate is not None else None

        last_use = await recorder.async_add_executor_job(
            get_last_statistics, self.hass, 1, self.statistic_id, True, set()
        )
        last_cost = await recorder.async_add_executor_job(
            get_last_statistics, self.hass, 1, self.cost_statistic_id, True, set()
        )
        have_use = bool(last_use and last_use.get(self.statistic_id))
        have_cost = bool(last_cost and last_cost.get(self.cost_statistic_id))
        need_full = not have_use or (rate is not None and not have_cost)

        if need_full:
            start_day = today - timedelta(days=INITIAL_HISTORY_DAYS)
        else:
            last_start = _ts_to_datetime(last_use[self.statistic_id][0]["start"])
            if self._latest_usage_hour is None:
                self._latest_usage_hour = last_start
            start_day = dt_util.as_local(last_start).date() - timedelta(days=REFETCH_DAYS)
        window_start = self._local_midnight_utc(start_day)

        # Cost is recalculated from the start of the last bill's period, and
        # never earlier, so older periods keep the prices of their own bills.
        cost_start = window_start
        if not need_full and bill_start is not None:
            cost_start = self._local_midnight_utc(bill_start)

        use_base = cost_base = 0.0
        if not need_full:
            use_base = await self._async_sum_before(self.statistic_id, window_start)
            if have_cost:
                cost_base = await self._async_sum_before(
                    self.cost_statistic_id, cost_start
                )

        usage = await self._async_fetch_usage(start_day, today)

        # Dominion fills hours it hasn't reported yet (including future hours
        # of today) with 0. Drop future readings and the run of zeros at the
        # end, so those hours stay empty until real data arrives.
        now = dt_util.utcnow()
        usage = [r for r in usage if dt_util.as_utc(r.timestamp) < now]
        while usage and float(usage[-1].consumption) == 0:
            usage.pop()
        if not usage:
            _LOGGER.debug("Dominion returned no usage for %s to %s", start_day, today)
            return

        # Group the 30-minute readings into hours (statistics are hourly, UTC).
        hourly: dict[datetime, float] = {}
        for reading in usage:
            hour = dt_util.as_utc(reading.timestamp).replace(
                minute=0, second=0, microsecond=0
            )
            if hour < window_start:
                continue
            hourly[hour] = hourly.get(hour, 0.0) + float(reading.consumption)
        if not hourly:
            return

        use_sum = use_base
        use_stats: list[StatisticData] = []
        for hour in sorted(hourly):
            use_sum += hourly[hour]
            use_stats.append(StatisticData(start=hour, state=hourly[hour], sum=use_sum))

        async_add_external_statistics(
            self.hass,
            StatisticMetaData(
                mean_type=StatisticMeanType.NONE,
                has_sum=True,
                name=f"Dominion Energy {self.account_number} consumption",
                source=DOMAIN,
                statistic_id=self.statistic_id,
                unit_class="energy",
                unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
            ),
            use_stats,
        )
        self._latest_usage_hour = max(hourly)

        if rate is None:
            _LOGGER.debug("No rate from the last bill yet; cost not updated")
            return

        # kWh per hour for the cost window: hours already saved before the
        # download window come from the recorder, the rest from this download.
        cost_hourly = await self._async_stored_hourly_use(cost_start, window_start)
        cost_hourly.update(hourly)

        # Each hour's share of the bill. On the Off-Peak Plan an hour is
        # weighted by its period's price, so peak hours cost more; on the
        # standard plan every kWh weighs the same. The weights are then scaled
        # so the hours of the last bill add up exactly to what it charged.
        is_tou = bool(forecast and forecast.is_tou)
        prices = self.tou_prices
        eastern = dt_util.get_time_zone(tou.TIME_ZONE)

        def weight(hour: datetime) -> float:
            if not is_tou:
                return 1.0
            return tou.price_at(hour.astimezone(eastern), prices)

        bill_from = self._local_midnight_utc(bill_start) if bill_start else None
        bill_to = (
            self._local_midnight_utc(bill_end + timedelta(days=1)) if bill_end else None
        )
        weighted_bill = sum(
            kwh * weight(hour)
            for hour, kwh in cost_hourly.items()
            if bill_from is not None and bill_to is not None and bill_from <= hour < bill_to
        )
        if bill and weighted_bill > 0:
            factor = bill.charges / weighted_bill
        else:
            # No usable bill window: fall back to the bill's average price.
            factor = rate if not is_tou else rate / (
                sum(prices.values()) / len(prices)
            )

        cost_sum = cost_base
        cost_stats: list[StatisticData] = []
        for hour in sorted(cost_hourly):
            if hour < cost_start:
                continue
            # Hours after the bill use the same scale as an estimate, and are
            # corrected when the next bill arrives.
            dollars = cost_hourly[hour] * weight(hour) * factor
            cost_sum += dollars
            cost_stats.append(StatisticData(start=hour, state=dollars, sum=cost_sum))

        async_add_external_statistics(
            self.hass,
            StatisticMetaData(
                mean_type=StatisticMeanType.NONE,
                has_sum=True,
                name=f"Dominion Energy {self.account_number} cost",
                source=DOMAIN,
                statistic_id=self.cost_statistic_id,
                unit_class=None,
                unit_of_measurement="USD",
            ),
            cost_stats,
        )
        _LOGGER.debug(
            "Wrote %s hours of usage and %s hours of cost (bill %s to %s, TOU %s, scale %.4f)",
            len(use_stats),
            len(cost_stats),
            bill_start,
            bill_end,
            is_tou,
            factor,
        )
