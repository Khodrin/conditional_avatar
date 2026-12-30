"""Conditional Avatar: image and text entities that depend on conditions."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .evaluator import RuleEvaluator
from .rules_table import async_setup_rules_table
from .storage import async_delete_uploads, referenced_uploads

PLATFORMS = [Platform.IMAGE, Platform.SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up what all avatars share."""
    await async_setup_rules_table(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a conditional avatar from a config entry."""
    evaluator = RuleEvaluator(hass, entry)
    await evaluator.async_start()
    entry.runtime_data = evaluator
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
