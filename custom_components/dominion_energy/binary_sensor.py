"""On-peak binary sensor for the Dominion Energy Off-Peak Plan."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import tou
from .coordinator import DominionConfigEntry, DominionCoordinator
from .entity import DominionTouEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DominionConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the on-peak sensor, only for accounts on the Off-Peak Plan."""
    coordinator = entry.runtime_data
    if coordinator.tou_at_setup:
        async_add_entities([OnPeakBinarySensor(coordinator)])


class OnPeakBinarySensor(DominionTouEntity, BinarySensorEntity):
    """On while on-peak (most expensive) pricing is in effect."""

    _attr_icon = "mdi:transmission-tower-export"

    def __init__(self, coordinator: DominionCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator, "tou_on_peak", "On-peak")

    @property
    def is_on(self) -> bool:
        """True during on-peak hours."""
        return self.period == tou.ON_PEAK
