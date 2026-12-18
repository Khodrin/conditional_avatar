"""Conditional Avatar: image entities whose picture depends on conditions."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .storage import async_delete_uploads, referenced_uploads

PLATFORMS = [Platform.IMAGE]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a conditional avatar from a config entry."""
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete uploaded images that only this entry used."""
    in_use: set[str] = set()
    for other in hass.config_entries.async_entries(DOMAIN):
        if other.entry_id != entry.entry_id:
            in_use |= referenced_uploads(other.options)
    await async_delete_uploads(hass, referenced_uploads(entry.options) - in_use)


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload when options (rules) change."""
    await hass.config_entries.async_reload(entry.entry_id)
