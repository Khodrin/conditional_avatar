"""Text (sensor) entity whose state changes depending on conditions."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_DEFAULT_TEXT
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the text entity for this config entry."""
    async_add_entities([ConditionalAvatarText(entry)])


class ConditionalAvatarText(SensorEntity):
    """Text of the active rule; the default text if it has none."""

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_translation_key = "text"

    def __init__(self, entry: ConfigEntry) -> None:
        self._evaluator = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_text"
        self._attr_device_info = device_info(entry)
        self._default: str = entry.options.get(CONF_DEFAULT_TEXT, "")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            self._evaluator.async_add_listener(self.async_write_ha_state)
        )

    @property
    def native_value(self) -> str | None:
        rule = self._evaluator.active
        return (rule.text if rule else "") or self._default or None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"active_rule": self._evaluator.active_name}
