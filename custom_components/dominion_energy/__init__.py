"""Dominion Energy (Unofficial) integration.

Imports 30-minute electricity usage from a Dominion Energy (Virginia /
North Carolina) account into Home Assistant's long-term statistics so it
can be used in the Energy dashboard, using the dompower library.
"""

from __future__ import annotations

from datetime import datetime
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval

from dompower import DompowerClient, DompowerError

from .const import CONF_ACCESS_TOKEN, CONF_REFRESH_TOKEN, TOKEN_KEEPALIVE_INTERVAL
from .coordinator import DominionConfigEntry, DominionCoordinator, is_auth_error

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: DominionConfigEntry) -> bool:
    """Set up Dominion Energy from a config entry."""

    @callback
    def _save_tokens(access_token: str, refresh_token: str) -> None:
        """Store refreshed tokens so they survive a restart."""
        hass.config_entries.async_update_entry(
            entry,
            data={
                **entry.data,
                CONF_ACCESS_TOKEN: access_token,
                CONF_REFRESH_TOKEN: refresh_token,
            },
        )

    client = DompowerClient(
        async_get_clientsession(hass),
        access_token=entry.data[CONF_ACCESS_TOKEN],
        refresh_token=entry.data[CONF_REFRESH_TOKEN],
        token_update_callback=_save_tokens,
    )

    coordinator = DominionCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    async def _keep_signed_in(_now: datetime) -> None:
        """Renew the Dominion sign-in before it expires."""
        try:
            await client.async_refresh_tokens()
        except DompowerError as err:
            if is_auth_error(err):
                _LOGGER.warning("Dominion sign-in could not be renewed: %s", err)
                entry.async_start_reauth(hass)
            else:
                # Network hiccup: the next attempt will try again.
                _LOGGER.debug("Dominion sign-in renewal failed, will retry: %s", err)

    entry.async_on_unload(
        async_track_time_interval(hass, _keep_signed_in, TOKEN_KEEPALIVE_INTERVAL)
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
