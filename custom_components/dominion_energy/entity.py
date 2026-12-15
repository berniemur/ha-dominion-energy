"""Shared entity helpers for Dominion Energy (Unofficial)."""

from __future__ import annotations

from datetime import datetime

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import tou
from .const import DOMAIN
from .coordinator import DominionCoordinator


def device_info(coordinator: DominionCoordinator) -> DeviceInfo:
    """Device shared by all entities of one Dominion account."""
    account = coordinator.account_number
    return DeviceInfo(
        identifiers={(DOMAIN, account)},
        name=f"Dominion Energy {account}",
        manufacturer="Dominion Energy",
        model="Electric account",
        entry_type=DeviceEntryType.SERVICE,
    )


class DominionTouEntity(CoordinatorEntity[DominionCoordinator]):
    """Base for Off-Peak Plan entities, which change on the hour.

    Their state comes from the local clock and the published schedule, not
    from Dominion's data, so they refresh themselves at the top of each hour.
    """

    _attr_has_entity_name = True

    def __init__(self, coordinator: DominionCoordinator, key: str, name: str) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.account_number}_{key}"
        self._attr_name = name
        self._attr_device_info = device_info(coordinator)

    async def async_added_to_hass(self) -> None:
        """Refresh at the top of every hour."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_change(self.hass, self._on_hour, minute=0, second=0)
        )

    @callback
    def _on_hour(self, _now: datetime) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """The schedule is known locally, so it is always available."""
        return True

    @staticmethod
    def now_local() -> datetime:
        """Current time in Dominion's time zone (Eastern)."""
        return dt_util.now(dt_util.get_time_zone(tou.TIME_ZONE))

    @property
    def period(self) -> str:
        """Current Off-Peak Plan period."""
        return tou.period_at(self.now_local())
