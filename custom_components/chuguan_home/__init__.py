"""The chuguan_home integration."""

from __future__ import annotations

from custom_components.chuguan_home.chuguan.error import InvalidAuth
from homeassistant.config_entries import ConfigEntry, ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
import logging
from .chuguan.hub import Hub
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from .const import CONF_BRAND, CONF_UUID, CONF_USER_ID, CONF_HOME_ID, CONF_PROVINCE

_LOGGER = logging.getLogger(__name__)

# TODO List the platforms that you want to support.
# For your initial PR, limit it to 1 platform.
PLATFORMS: list[Platform] = [Platform.SWITCH, Platform.LIGHT, Platform.COVER, Platform.BUTTON, Platform.CLIMATE, Platform.VALVE, Platform.CAMERA]

type HubConfigEntry = ConfigEntry[Hub]

# TODO Update entry annotation
async def async_setup_entry(hass: HomeAssistant, entry: HubConfigEntry) -> bool:
    """Set up chuguan_home from a config entry."""

    # TODO 1. Create API instance
    # TODO 2. Validate the API connection (and authentication)
    # TODO 3. Store an API object for your platforms to access
    # entry.runtime_data = MyAPI(...)

    # TODO 4. Create an instance of your platform class
    # TODO 5. Add the instance to hass.data

    hub = Hub(hass, entry.data[CONF_BRAND], entry.data[CONF_UUID], entry.data[CONF_PROVINCE], entry.data[CONF_USERNAME], entry.data[CONF_USER_ID], entry.data[CONF_HOME_ID])
    try:
        await hub.async_get_devices()
        try:
            await hub.choose_home()
        except Exception as e:
            """Choose home failed"""
        hub.setup_transport()
        entry.runtime_data = hub
        hub._entry_id = entry.entry_id
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        return True
    except InvalidAuth as e:
        await hass.async_add_executor_job(hub.stop)
        _LOGGER.error("InvalidAuth %s", e)
        raise ConfigEntryAuthFailed from e
    except Exception as e:
        await hass.async_add_executor_job(hub.stop)
        _LOGGER.error("async_get_devices failed %s", e)
        raise ConfigEntryNotReady from e


# TODO Update entry annotation
async def async_unload_entry(hass: HomeAssistant, entry: HubConfigEntry) -> bool:
    """Unload a config entry."""
    hub = entry.runtime_data
    if hub is not None:
        await hass.async_add_executor_job(hub.stop)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
