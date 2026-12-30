"""Image entity whose picture changes depending on conditions."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.image import ImageEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import CONF_DEFAULT_IMAGE
from .entity import device_info
from .loader import async_load_image, guess_content_type

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the avatar entity for this config entry."""
    async_add_entities([ConditionalAvatarImage(hass, entry)])


class ConditionalAvatarImage(ImageEntity):
    """First rule whose conditions all pass decides the picture; else default."""

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass)
        self._evaluator = entry.runtime_data
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = device_info(entry)
        self._default: str = entry.options.get(
            CONF_DEFAULT_IMAGE, entry.data.get(CONF_DEFAULT_IMAGE, "")
        )
        self._source: str = ""
        self._cache: tuple[str, bytes] | None = None
        self._attr_content_type = "image/png"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._update_source()
        self.async_on_remove(
            self._evaluator.async_add_listener(self._handle_rule_change)
        )

    @callback
    def _handle_rule_change(self) -> None:
        self._update_source()
        self.async_write_ha_state()

    @callback
    def _update_source(self) -> None:
        """Show the active rule's image; does nothing if it is already shown."""
        rule = self._evaluator.active
        source = rule.image if rule else self._default
        if source == self._source:
            return

        self._source = source
        self._cache = None
        self._attr_content_type = guess_content_type(source)
        self._attr_image_last_updated = dt_util.utcnow()
        _LOGGER.debug(
            "%s: now showing %s (%s)",
            self.entity_id,
            source,
            self._evaluator.active_name,
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {
            "active_rule": self._evaluator.active_name,
            "source": self._source,
        }
        if self._evaluator.invalid:
            attrs["invalid_rules"] = self._evaluator.invalid
        return attrs

    # ----- image loading -------------------------------------------------

    async def async_image(self) -> bytes | None:
        source = self._source
        if not source:
            return None
        if self._cache and self._cache[0] == source:
            return self._cache[1]

        loaded = await async_load_image(self.hass, source)
        if loaded is None:
            return None
        self._cache = (source, loaded[0])
        self._attr_content_type = loaded[1]
        return loaded[0]
