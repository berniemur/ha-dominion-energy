"""Bill sensors for Dominion Energy (Unofficial)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import EntityCategory, UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import tou
from .coordinator import DominionConfigEntry, DominionCoordinator, DominionData
from .entity import DominionTouEntity, device_info


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return None


def _last_bill(data: DominionData) -> Any:
    return data.forecast.last_bill if data.forecast else None


@dataclass(frozen=True, kw_only=True)
class DominionSensorDescription(SensorEntityDescription):
    """Describes a Dominion sensor."""

    value_fn: Callable[[DominionData], Any]
    attr_fn: Callable[[DominionData], dict[str, Any] | None] = lambda d: None


SENSORS: tuple[DominionSensorDescription, ...] = (
    DominionSensorDescription(
        key="last_bill_charges",
        translation_key="last_bill_charges",
        name="Last bill amount",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="USD",
        suggested_display_precision=2,
        value_fn=lambda d: (b.charges if (b := _last_bill(d)) else None),
        attr_fn=lambda d: (
            {
                "bill_period_start": b.period_start.isoformat() if b.period_start else None,
                "bill_period_end": b.period_end.isoformat() if b.period_end else None,
            }
            if (b := _last_bill(d))
            else None
        ),
    ),
    DominionSensorDescription(
        key="last_bill_usage",
        translation_key="last_bill_usage",
        name="Last bill usage",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=0,
        value_fn=lambda d: (b.usage if (b := _last_bill(d)) else None),
    ),
    DominionSensorDescription(
        key="current_period_usage",
        translation_key="current_period_usage",
        name="Current billing period usage",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=0,
        # No state_class on purpose: the Energy dashboard uses the imported
        # statistic, not this sensor, so it must not create a second total.
        value_fn=lambda d: d.forecast.current_usage_kwh if d.forecast else None,
    ),
    DominionSensorDescription(
        key="effective_rate",
        translation_key="effective_rate",
        name="Effective rate",
        native_unit_of_measurement="USD/kWh",
        suggested_display_precision=4,
        value_fn=lambda d: d.forecast.derived_rate if d.forecast else None,
    ),
    DominionSensorDescription(
        key="current_period_end",
        translation_key="current_period_end",
        name="Current billing period ends",
        device_class=SensorDeviceClass.DATE,
        value_fn=lambda d: _as_date(d.forecast.current_period_end) if d.forecast else None,
    ),
    DominionSensorDescription(
        key="rate_plan",
        translation_key="rate_plan",
        name="Rate plan",
        icon="mdi:clock-time-four-outline",
        value_fn=lambda d: (
            ("Time-of-use" if d.forecast.is_tou else "Standard") if d.forecast else None
        ),
    ),
    DominionSensorDescription(
        key="latest_usage_data",
        translation_key="latest_usage_data",
        name="Latest usage data",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.latest_usage_hour,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DominionConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        DominionSensor(coordinator, desc) for desc in SENSORS
    ]
    # Off-Peak Plan sensors only for accounts on that plan.
    if coordinator.tou_at_setup:
        entities += [
            TouPeriodSensor(coordinator),
            TouPriceSensor(coordinator),
            TouNextChangeSensor(coordinator),
        ]
    async_add_entities(entities)


class DominionSensor(CoordinatorEntity[DominionCoordinator], SensorEntity):
    """A Dominion Energy sensor."""

    _attr_has_entity_name = True
    entity_description: DominionSensorDescription

    def __init__(
        self, coordinator: DominionCoordinator, description: DominionSensorDescription
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.account_number}_{description.key}"
        self._attr_device_info = device_info(coordinator)

    @property
    def native_value(self) -> Any:
        """Return the sensor value."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes, such as the bill period."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.attr_fn(self.coordinator.data)


class TouPeriodSensor(DominionTouEntity, SensorEntity):
    """Current Off-Peak Plan period: On-peak, Off-peak or Super off-peak."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(tou.PERIOD_LABELS.values())
    _attr_icon = "mdi:clock-time-four-outline"

    def __init__(self, coordinator: DominionCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator, "tou_period", "Price period")

    @property
    def native_value(self) -> str:
        """Current period."""
        return tou.PERIOD_LABELS[self.period]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Season and the raw period key, handy in automations."""
        now = self.now_local()
        return {"season": tou.season(now.date()), "period_key": self.period}


class TouPriceSensor(DominionTouEntity, SensorEntity):
    """Off-Peak Plan price right now, in $/kWh."""

    _attr_native_unit_of_measurement = "USD/kWh"
    _attr_suggested_display_precision = 4
    _attr_icon = "mdi:currency-usd"

    def __init__(self, coordinator: DominionCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator, "tou_price", "Current price")

    @property
    def native_value(self) -> float:
        """Current price from the plan's price table."""
        return tou.price_at(self.now_local(), self.coordinator.tou_prices)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The full price table in use."""
        return {f"price_{k}": v for k, v in self.coordinator.tou_prices.items()}


class TouNextChangeSensor(DominionTouEntity, SensorEntity):
    """When the Off-Peak Plan price next changes."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clock-end"

    def __init__(self, coordinator: DominionCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator, "tou_next_change", "Next price change")

    @property
    def native_value(self) -> datetime:
        """Time of the next change."""
        return tou.next_change(self.now_local())[0]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The period and price that start then."""
        when, period = tou.next_change(self.now_local())
        return {
            "next_period": tou.PERIOD_LABELS[period],
            "next_price": tou.price_at(when, self.coordinator.tou_prices),
        }
