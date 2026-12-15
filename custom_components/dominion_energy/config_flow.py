"""Config flow for Dominion Energy (Unofficial).

Steps:
  user      -> Dominion email + password
  tfa_target-> pick where to send the verification code (text or email)
  tfa_code  -> enter the code Dominion sent
  account   -> pick the account, only if there is more than one

Your password is used only to sign in and is NOT saved. Home Assistant keeps
the sign-in tokens Dominion returns and refreshes them automatically.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import (
    async_create_clientsession,
    async_get_clientsession,
)

from dompower import (
    AccountInfo,
    CannotConnectError,
    DompowerClient,
    DompowerError,
    GigyaAuthenticator,
    InvalidCredentialsError,
    TFAExpiredError,
    TFATarget,
    TFAVerificationError,
    TokenPair,
)

from . import tou
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_NUMBER,
    CONF_METER_NUMBER,
    CONF_REFRESH_TOKEN,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

CONF_TARGET = "target"
CONF_CODE = "code"
CONF_ACCOUNT = "account"


class DominionEnergyConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Dominion Energy."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Off-Peak Plan prices."""
        return DominionEnergyOptionsFlow()

    def __init__(self) -> None:
        """Initialize the flow."""
        self._auth: GigyaAuthenticator | None = None
        self._username: str | None = None
        self._targets: dict[str, TFATarget] = {}
        self._target: TFATarget | None = None
        self._tokens: TokenPair | None = None
        self._accounts: dict[str, AccountInfo] = {}

    # ------------------------------------------------------------------ sign in

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the Dominion email and password."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._username = user_input[CONF_USERNAME]
            # Separate session so Dominion's login cookies stay out of the
            # session shared by the rest of Home Assistant.
            self._auth = GigyaAuthenticator(async_create_clientsession(self.hass))
            try:
                await self._auth.async_init_session()
                result = await self._auth.async_submit_credentials(
                    self._username, user_input[CONF_PASSWORD]
                )
                if not result.tfa_required:
                    # Rare: Dominion skipped the verification code.
                    self._tokens = await self._auth._async_complete_login()  # noqa: SLF001
                    return await self._async_after_login()
                targets = await self._auth.async_get_tfa_options()
            except InvalidCredentialsError:
                errors["base"] = "invalid_auth"
            except CannotConnectError:
                errors["base"] = "cannot_connect"
            except DompowerError:
                _LOGGER.exception("Dominion sign-in failed")
                errors["base"] = "unknown"
            else:
                if not targets:
                    errors["base"] = "no_tfa_targets"
                else:
                    self._targets = {t.id: t for t in targets}
                    return await self.async_step_tfa_target()

        default_user = self._username or ""
        if self.source == SOURCE_REAUTH:
            default_user = self._get_reauth_entry().data.get(CONF_USERNAME, "")
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME, default=default_user): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            errors=errors,
        )

    async def async_step_tfa_target(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick where Dominion should send the verification code."""
        assert self._auth is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            chosen = self._targets[user_input[CONF_TARGET]]
            try:
                # Listing the options starts a verification for every method,
                # so start it again for just the one that was picked.
                fresh = await self._auth.async_get_tfa_options(chosen.provider)
                target = next((t for t in fresh if t.id == chosen.id), None)
                if target is None and fresh:
                    target = fresh[0]
                if target is None:
                    errors["base"] = "no_tfa_targets"
                else:
                    await self._auth.async_send_tfa_code(target)
                    self._target = target
                    return await self.async_step_tfa_code()
            except CannotConnectError:
                errors["base"] = "cannot_connect"
            except DompowerError:
                _LOGGER.exception("Could not send the Dominion verification code")
                errors["base"] = "unknown"

        options = {
            target_id: (
                f"Text message to {t.obfuscated}"
                if t.provider.value == "gigyaPhone"
                else f"Email to {t.obfuscated}"
            )
            for target_id, t in self._targets.items()
        }
        return self.async_show_form(
            step_id="tfa_target",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TARGET, default=next(iter(options))): vol.In(
                        options
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_tfa_code(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Enter the verification code."""
        assert self._auth is not None and self._target is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                self._tokens = await self._auth.async_verify_tfa_code(
                    user_input[CONF_CODE].strip()
                )
            except TFAExpiredError:
                return self.async_abort(reason="code_expired")
            except TFAVerificationError:
                errors["base"] = "invalid_code"
            except CannotConnectError:
                errors["base"] = "cannot_connect"
            except DompowerError:
                _LOGGER.exception("Dominion code verification failed")
                errors["base"] = "unknown"
            else:
                return await self._async_after_login()

        return self.async_show_form(
            step_id="tfa_code",
            data_schema=vol.Schema({vol.Required(CONF_CODE): str}),
            description_placeholders={"target": self._target.obfuscated},
            errors=errors,
        )

    # ---------------------------------------------------------------- accounts

    async def _async_after_login(self) -> ConfigFlowResult:
        """Signed in: find the account and meter."""
        assert self._tokens is not None
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(),
                data_updates={
                    CONF_ACCESS_TOKEN: self._tokens.access_token,
                    CONF_REFRESH_TOKEN: self._tokens.refresh_token,
                },
            )

        client = DompowerClient(
            async_get_clientsession(self.hass),
            access_token=self._tokens.access_token,
            refresh_token=self._tokens.refresh_token,
            token_update_callback=self._remember_tokens,
        )
        try:
            accounts = await client.async_get_accounts()
        except DompowerError:
            _LOGGER.exception("Could not read Dominion accounts")
            return self.async_abort(reason="cannot_read_accounts")

        usable = [a for a in accounts if a.primary_meter is not None]
        if not usable:
            return self.async_abort(reason="no_accounts")
        self._accounts = {a.account_number: a for a in usable}
        if len(usable) == 1:
            return await self._async_create(usable[0])
        return await self.async_step_account()

    def _remember_tokens(self, access_token: str, refresh_token: str) -> None:
        """Keep tokens if the library refreshes them during setup."""
        self._tokens = TokenPair(access_token=access_token, refresh_token=refresh_token)

    async def async_step_account(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick an account when there is more than one."""
        if user_input is not None:
            return await self._async_create(self._accounts[user_input[CONF_ACCOUNT]])

        options = {
            number: f"{a.display_name} - {a.service_address}"
            for number, a in self._accounts.items()
        }
        return self.async_show_form(
            step_id="account",
            data_schema=vol.Schema({vol.Required(CONF_ACCOUNT): vol.In(options)}),
        )

    async def _async_create(self, account: AccountInfo) -> ConfigFlowResult:
        """Create the config entry."""
        assert self._tokens is not None
        meter = account.primary_meter
        assert meter is not None
        await self.async_set_unique_id(account.account_number)
        existing = self.hass.config_entries.async_entry_for_domain_unique_id(
            DOMAIN, account.account_number
        )
        if existing is not None:
            # Signing in again through "Add integration": save the new
            # sign-in on the existing entry instead of turning it away.
            return self.async_update_reload_and_abort(
                existing,
                data_updates={
                    CONF_USERNAME: self._username,
                    CONF_ACCESS_TOKEN: self._tokens.access_token,
                    CONF_REFRESH_TOKEN: self._tokens.refresh_token,
                },
                reason="reauth_successful",
            )
        return self.async_create_entry(
            title=f"Dominion Energy {account.account_number}",
            data={
                CONF_USERNAME: self._username,
                CONF_ACCESS_TOKEN: self._tokens.access_token,
                CONF_REFRESH_TOKEN: self._tokens.refresh_token,
                CONF_ACCOUNT_NUMBER: account.account_number,
                CONF_METER_NUMBER: meter.device_id,
            },
        )

    # ------------------------------------------------------------------ reauth

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Dominion sign-in expired; sign in again."""
        self._username = entry_data.get(CONF_USERNAME)
        return await self.async_step_user()


class DominionEnergyOptionsFlow(OptionsFlow):
    """Edit the Off-Peak Plan prices used by the time-of-use sensors.

    Only matters for accounts on Dominion's Off-Peak Plan. Dominion posts the
    current prices at dominionenergy.com/virginia/rates-and-tariffs/off-peak-plan.
    """

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show and save the price table."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        current = {**tou.DEFAULT_PRICES, **self.config_entry.options}
        schema = vol.Schema(
            {
                vol.Required(key, default=float(current[key])): vol.All(
                    vol.Coerce(float), vol.Range(min=0, max=5)
                )
                for key in tou.DEFAULT_PRICES
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
