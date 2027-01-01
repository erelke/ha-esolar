"""Config flow for eSolar integration."""
from __future__ import annotations

import logging
from typing import Any

import requests
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_REGION, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig

from .const import (
    CONF_APP_PROJECT_NAME,
    CONF_INVERTER_SENSORS,
    CONF_MONITORED_SITES,
    CONF_PLANT_UID,
    CONF_PORTAL_URL,
    CONF_PV_GRID_DATA,
    DEFAULT_APP_PROJECT_NAME,
    DOMAIN,
    CONF_PLANT_UPDATE_INTERVAL,
    CONF_UPDATE_INTERVAL,
    CONF_REGION,
    CONF_REGION_EU,
    CONF_REGION_IN,
    CONF_REGION_CN
)
from .esolar import (
    NoPlantsError,
    PlantNotFoundError,
    PortalUrlError,
    clear_user_tokens,
    esolar_web_authenticate,
    normalize_app_project_name,
    normalize_portal_origin,
    SessionAuthError,
    web_get_plant,
    web_get_plant_by_uid,
)
from .tls import CertificateChainError

CONF_TITLE = "SAJ eSolar"

_LOGGER = logging.getLogger(__name__)

def _user_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    """Login form. Portal URL and plant UID are optional; app project name defaults to elekeeper."""
    defaults = defaults or {}
    username = defaults.get(CONF_USERNAME)
    return vol.Schema(
        {
            vol.Required(
                CONF_REGION, default=defaults.get(CONF_REGION, CONF_REGION_EU)
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[CONF_REGION_EU, CONF_REGION_IN, CONF_REGION_CN],
                    translation_key=CONF_REGION,
                )
            ),
            vol.Required(
                CONF_USERNAME,
                description={"suggested_value": username} if username else {},
            ): str,
            vol.Required(CONF_PASSWORD): str,
            vol.Optional(
                CONF_PORTAL_URL,
                description={
                    "suggested_value": defaults.get(CONF_PORTAL_URL) or ""
                },
            ): str,
            vol.Optional(
                CONF_APP_PROJECT_NAME,
                description={
                    "suggested_value": defaults.get(CONF_APP_PROJECT_NAME)
                    or DEFAULT_APP_PROJECT_NAME
                },
            ): str,
            vol.Optional(
                CONF_PLANT_UID,
                description={"suggested_value": defaults.get(CONF_PLANT_UID) or ""},
            ): str,
        }
    )


def _config_data(user_input: dict[str, Any]) -> dict[str, Any]:
    """Keep only connection fields, dropping empty optional fields and default values."""
    data = {
        CONF_REGION: user_input[CONF_REGION],
        CONF_USERNAME: user_input[CONF_USERNAME],
        CONF_PASSWORD: user_input[CONF_PASSWORD],
    }
    portal = normalize_portal_origin(user_input.get(CONF_PORTAL_URL))
    if portal:
        data[CONF_PORTAL_URL] = portal
    app_project_name = normalize_app_project_name(
        user_input.get(CONF_APP_PROJECT_NAME)
    )
    if app_project_name != DEFAULT_APP_PROJECT_NAME:
        data[CONF_APP_PROJECT_NAME] = app_project_name
    plant_uid = str(user_input.get(CONF_PLANT_UID) or "").strip()
    if plant_uid:
        data[CONF_PLANT_UID] = plant_uid
    return data


def _merge_config(existing: dict[str, Any], user_input: dict[str, Any]) -> dict[str, Any]:
    """Apply the form onto an existing entry, including cleared optional fields."""
    cleaned = _config_data(user_input)
    data = {**existing, **cleaned}
    if CONF_PORTAL_URL not in cleaned:
        data.pop(CONF_PORTAL_URL, None)
    if CONF_APP_PROJECT_NAME not in cleaned:
        data.pop(CONF_APP_PROJECT_NAME, None)
    if CONF_PLANT_UID not in cleaned:
        data.pop(CONF_PLANT_UID, None)
    return data


def _clear_tokens_if_project_changed(
    entry_data: dict[str, Any], new_data: dict[str, Any]
) -> None:
    """Drop the cached token when the white-label project name changes."""
    old_name = normalize_app_project_name(entry_data.get(CONF_APP_PROJECT_NAME))
    new_name = normalize_app_project_name(new_data.get(CONF_APP_PROJECT_NAME))
    if old_name != new_name:
        clear_user_tokens(new_data[CONF_USERNAME], new_data[CONF_PASSWORD])

class ESolarHub:
    """SAJ eSolar configuration validations."""

    def __init__(self) -> None:
        """Initialize."""
        self.plant_list: dict[str, Any] = {}

    def auth_and_get_solar_plants(
        self,
        region: str,
        username: str,
        password: str,
        portal_url: str | None = None,
        plant_uid: str | None = None,
        app_project_name: str | None = None,
    ) -> bool:
        """Download and list available plants, or the one fixed UID."""
        try:
            for attempt in range(2):
                try:
                    if attempt > 0:
                        clear_user_tokens(username, password)
                    session = esolar_web_authenticate(
                        region,
                        username,
                        password,
                        force_login=attempt > 0,
                        portal_url=portal_url,
                        app_project_name=app_project_name,
                    )
                    if plant_uid:
                        plants = web_get_plant_by_uid(
                            region, session, plant_uid
                        ).get("plantList")
                    else:
                        plants = web_get_plant(region, session).get("plantList")
                    self.plant_list = plants or []
                    if not self.plant_list:
                        raise NoPlantsError("No accessible plants configured")
                    return True
                except SessionAuthError:
                    if attempt == 0:
                        _LOGGER.warning(
                            "SAJ session rejected during setup for %s, retrying login",
                            username,
                        )
                        continue
                    return False
        except (PortalUrlError, PlantNotFoundError, NoPlantsError):
            raise
        except requests.exceptions.HTTPError:
            _LOGGER.error("Login: HTTPError")
            return False
        except (CertificateChainError, requests.exceptions.SSLError) as err:
            _LOGGER.error("Login: certificate verification failed: %s", err)
            raise CertificateVerifyFailed from err
        except requests.exceptions.ConnectionError:
            _LOGGER.error("Login: ConnectionError")
            return False
        except requests.exceptions.Timeout:
            _LOGGER.error("Login: Timeout")
            return False
        except requests.exceptions.RequestException:
            _LOGGER.error("Login: RequestException")
            return False
        except ValueError as err:
            _LOGGER.error("Login failed: %s", err)
            return False
        return False


async def validate_input(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, Any]:
    """Validate that the user input allows us to connect and fetch list of sites."""

    hub = ESolarHub()
    if not await hass.async_add_executor_job(
        hub.auth_and_get_solar_plants,
        data[CONF_REGION],
        data[CONF_USERNAME],
        data[CONF_PASSWORD],
        data.get(CONF_PORTAL_URL),
        data.get(CONF_PLANT_UID),
        data.get(CONF_APP_PROJECT_NAME),
    ):
        raise InvalidAuth
    return {"plant_list": hub.plant_list}


def _flow_error(err: Exception) -> str:
    """Map a setup failure to a config-flow error key."""
    if isinstance(err, PortalUrlError):
        return "invalid_portal"
    if isinstance(err, PlantNotFoundError):
        return "plant_not_found"
    if isinstance(err, NoPlantsError):
        return "no_plants"
    if isinstance(err, CertificateVerifyFailed):
        return "certificate_verify_failed"
    if isinstance(err, CannotConnect):
        return "cannot_connect"
    if isinstance(err, InvalidAuth):
        return "invalid_auth"
    return "unknown"

class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for eSolar."""

    VERSION = 2

    def __init__(self):
        """Set up the the config flow."""
        self.sites = {}
        self.data = {}

    async def async_step_reauth(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle reauthentication after the API rejects the stored session."""
        reauth_entry = self._get_reauth_entry()
        errors: dict[str, str] = {}

        if user_input is None:
            return self.async_show_form(
                step_id="reauth",
                data_schema=_user_schema(reauth_entry.data),
            )

        try:
            data = _merge_config(dict(reauth_entry.data), user_input)
            await validate_input(self.hass, data)
        except Exception as err:  # pylint: disable=broad-except
            if not isinstance(
                err, _KNOWN_FLOW_ERRORS
            ):
                _LOGGER.exception("Unexpected exception during reauth")
            errors["base"] = _flow_error(err)
        else:
            clear_user_tokens(user_input[CONF_USERNAME], user_input[CONF_PASSWORD])
            return self.async_update_reload_and_abort(
                reauth_entry,
                data=data,
            )

        return self.async_show_form(
            step_id="reauth",
            data_schema=_user_schema(user_input),
            errors=errors,
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial step. Username and password."""
        if user_input is None:
            return self.async_show_form(step_id="user", data_schema=_user_schema())

        errors = {}
        try:
            self.data = _config_data(user_input)
            info = await validate_input(self.hass, self.data)
        except Exception as err:  # pylint: disable=broad-except
            if not isinstance(
                err, _KNOWN_FLOW_ERRORS
            ):
                _LOGGER.exception("Unexpected exception")
            errors["base"] = _flow_error(err)
        else:
            self.sites = [site["plantName"] for site in info["plant_list"]]
            if len(self.sites) == 1:
                return self.async_create_entry(
                    title=CONF_TITLE,
                    data=self.data,
                    options={
                        CONF_MONITORED_SITES: self.sites,
                        CONF_INVERTER_SENSORS: True,
                        CONF_PV_GRID_DATA: True,
                        CONF_PLANT_UPDATE_INTERVAL: 10
                    },
                )

            # Account has more than one site, select sites to add

            return await self.async_step_sites()

        return self.async_show_form(
            step_id="user", data_schema=_user_schema(user_input), errors=errors
        )

    async def async_step_sites(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the second step. Select which sites to use."""

        errors = {}
        if user_input is not None:
            if len(user_input[CONF_MONITORED_SITES]) > 0:
                user_input.update({CONF_INVERTER_SENSORS: True})
                user_input.update({CONF_PV_GRID_DATA: True})
                user_input.update({CONF_PLANT_UPDATE_INTERVAL: 10})
                return self.async_create_entry(
                    title=CONF_TITLE, data=self.data, options=user_input
                )

            errors["base"] = "no_sites"

        return self.async_show_form(
            step_id="sites",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_MONITORED_SITES, default=self.sites
                    ): cv.multi_select(self.sites),
                }
            ),
            errors=errors,
        )
    async def async_step_reconfigure_sites(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the second step. Select which sites to use."""

        errors = {}
        if user_input is not None:
            if len(user_input[CONF_MONITORED_SITES]) > 0:
                user_input.update({CONF_INVERTER_SENSORS: self._get_reconfigure_entry().options.get(CONF_INVERTER_SENSORS)})
                user_input.update({CONF_PV_GRID_DATA: self._get_reconfigure_entry().options.get(CONF_PV_GRID_DATA)})
                user_input.update({CONF_PLANT_UPDATE_INTERVAL: self._get_reconfigure_entry().options.get(CONF_PLANT_UPDATE_INTERVAL)})

                _LOGGER.debug(
                    f"Reconfigure: Store data in hass. {self.data}"
                )

                _clear_tokens_if_project_changed(
                    self._get_reconfigure_entry().data, self.data
                )
                return self.async_update_reload_and_abort(
                    self._get_reconfigure_entry(),
                    data=self.data,
                    options=user_input,
                    reload_even_if_entry_is_unchanged=False
                )

            errors["base"] = "no_sites"

        return self.async_show_form(
            step_id="reconfigure_sites",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_MONITORED_SITES, default=self.sites
                    ): cv.multi_select(self.sites),
                }
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
            self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle reconfiguration step."""
        errors = {}
        entry = self._get_reconfigure_entry()

        if user_input is None:
            return self.async_show_form(
                step_id="reconfigure", data_schema=_user_schema(entry.data)
            )

        try:
            self.data = _merge_config(dict(entry.data), user_input)
            info = await validate_input(self.hass, self.data)
        except Exception as err:  # pylint: disable=broad-except
            if not isinstance(
                err, _KNOWN_FLOW_ERRORS
            ):
                _LOGGER.exception("Unexpected exception")
            errors["base"] = _flow_error(err)
        else:
            self.sites = [site["plantName"] for site in info["plant_list"]]
            if len(self.sites) == 1:
                _clear_tokens_if_project_changed(entry.data, self.data)
                return self.async_update_reload_and_abort(
                    self._get_reconfigure_entry(),
                    data=self.data,
                    options={
                        CONF_MONITORED_SITES: self.sites,
                        CONF_INVERTER_SENSORS: self._get_reconfigure_entry().options.get(CONF_INVERTER_SENSORS),
                        CONF_PV_GRID_DATA: self._get_reconfigure_entry().options.get(CONF_PV_GRID_DATA),
                        CONF_PLANT_UPDATE_INTERVAL: self._get_reconfigure_entry().options.get(CONF_PLANT_UPDATE_INTERVAL),
                    },
                    reload_even_if_entry_is_unchanged=False,
                )
            return await self.async_step_reconfigure_sites()

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_user_schema(user_input),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Create the options flow."""
        return OptionsFlowHandler(config_entry)


class OptionsFlowHandler(config_entries.OptionsFlow):
    """Handle a options flow for eSolar."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        """Initialize options flow."""


    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage the options."""
        if user_input is not None:
            user_input.update(
                {
                    CONF_MONITORED_SITES: self.config_entry.options.get(
                        CONF_MONITORED_SITES
                    )
                }
            )
            return self.async_create_entry(title=CONF_TITLE, data=user_input)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_INVERTER_SENSORS,
                        default=self.config_entry.options.get(CONF_INVERTER_SENSORS),
                    ): bool,
                    vol.Required(
                        CONF_PV_GRID_DATA,
                        default=self.config_entry.options.get(CONF_PV_GRID_DATA),
                    ): bool,
                    vol.Required(
                        CONF_PLANT_UPDATE_INTERVAL,
                        default=self.config_entry.options.get(
                            CONF_PLANT_UPDATE_INTERVAL, CONF_UPDATE_INTERVAL
                        ),
                    ): vol.All(vol.Coerce(int), vol.Range(min=1, max=1440)),
                }
            ),
        )


class CertificateVerifyFailed(HomeAssistantError):
    """The portal TLS chain could not be verified."""


class CannotConnect(HomeAssistantError):
    """Error to indicate we cannot connect."""


class InvalidAuth(HomeAssistantError):
    """Error to indicate there is invalid auth."""


_KNOWN_FLOW_ERRORS = (
    PortalUrlError,
    PlantNotFoundError,
    NoPlantsError,
    CertificateVerifyFailed,
    CannotConnect,
    InvalidAuth,
)
