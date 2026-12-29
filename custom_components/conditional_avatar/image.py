"""Image entity whose picture changes depending on conditions."""

from __future__ import annotations

import logging
import mimetypes
import os
from pathlib import Path
from typing import Any

from homeassistant.components.image import ImageEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import CONF_DEFAULT_IMAGE, UPLOAD_PREFIX
from .entity import device_info
from .storage import resolve_upload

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
        ext = os.path.splitext(source.split("?")[0])[1]
        guessed = mimetypes.guess_type(f"image{ext}")[0] if ext else None
        self._attr_content_type = guessed or "image/png"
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

        data = await self._load(source)
        if data is not None:
            self._cache = (source, data)
        return data

    async def _load(self, source: str) -> bytes | None:
        if source.startswith(("http://", "https://")):
            try:
                session = async_get_clientsession(self.hass)
                async with session.get(source, timeout=10) as resp:
                    resp.raise_for_status()
                    ctype = resp.headers.get("Content-Type", "").split(";")[0]
                    if ctype.startswith("image/"):
                        self._attr_content_type = ctype
                    return await resp.read()
            except Exception as err:  # noqa: BLE001
                _LOGGER.error("Could not fetch image %s: %s", source, err)
                return None

        path = self._resolve_path(source)
        trusted = source.startswith(UPLOAD_PREFIX)  # our own storage folder
        try:
            return await self.hass.async_add_executor_job(
                self._read_file, path, trusted
            )
        except OSError as err:
            _LOGGER.error("Could not read image %s: %s", path, err)
            return None

    def _read_file(self, path: Path, trusted: bool) -> bytes:
        # Uploads live in .storage/ which is NOT on HA's external-path
        # allowlist, so only user-supplied paths are checked against it.
        if not trusted and not self.hass.config.is_allowed_path(str(path)):
            raise PermissionError(
                "path is not allowed - put the file in <config>/www "
                "(use /local/...) or add its folder to allowlist_external_dirs"
            )
        return path.read_bytes()

    def _resolve_path(self, source: str) -> Path:
        if source.startswith(UPLOAD_PREFIX):
            return resolve_upload(self.hass, source)
        if source.startswith("/local/"):
            return Path(self.hass.config.path("www", source[len("/local/"):]))
        path = Path(source)
        if path.is_absolute():
            return path
        return Path(self.hass.config.path(source))
