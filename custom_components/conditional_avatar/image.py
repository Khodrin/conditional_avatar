"""Image entity whose picture changes depending on template conditions."""

from __future__ import annotations

import logging
import mimetypes
from pathlib import Path
from typing import Any

from homeassistant.components.image import ImageEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import TemplateError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import (
    TrackTemplate,
    TrackTemplateResult,
    async_track_template_result,
)
from homeassistant.helpers.template import Template, result_as_boolean
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DEFAULT_IMAGE,
    CONF_RULE_CONDITION,
    CONF_RULE_IMAGE,
    CONF_RULE_NAME,
    CONF_RULES,
    UPLOAD_PREFIX,
)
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
    """An image entity: first rule whose template is true wins, else default."""

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass)
        self._entry = entry
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = None

        options = entry.options
        self._default = options.get(
            CONF_DEFAULT_IMAGE, entry.data.get(CONF_DEFAULT_IMAGE, "")
        )
        self._rules: list[tuple[str, Template, str]] = [
            (
                rule.get(CONF_RULE_NAME) or f"rule_{idx + 1}",
                Template(rule[CONF_RULE_CONDITION], hass),
                rule[CONF_RULE_IMAGE],
            )
            for idx, rule in enumerate(options.get(CONF_RULES, []))
        ]

        self._source: str = ""
        self._active_rule: str | None = None
        self._cache: tuple[str, bytes] | None = None
        self._attr_content_type = "image/png"

    # ----- lifecycle -----------------------------------------------------

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._evaluate()
        if self._rules:
            tracker = async_track_template_result(
                self.hass,
                [TrackTemplate(tpl, None) for _, tpl, _ in self._rules],
                self._handle_template_update,
            )
            self.async_on_remove(tracker.async_remove)

    @callback
    def _handle_template_update(
        self,
        event: Event[EventStateChangedData] | None,
        updates: list[TrackTemplateResult],
    ) -> None:
        if self._evaluate():
            self.async_write_ha_state()

    # ----- logic ---------------------------------------------------------

    @callback
    def _evaluate(self) -> bool:
        """Pick the image. Returns True if the picture changed."""
        source, active = self._default, None
        for name, template, image in self._rules:
            try:
                rendered = template.async_render(parse_result=False)
            except TemplateError as err:
                _LOGGER.warning("Rule '%s' failed to render: %s", name, err)
                continue
            if result_as_boolean(rendered):
                source, active = image, name
                break

        self._active_rule = active
        if source == self._source:
            return False

        self._source = source
        self._cache = None
        guessed, _ = mimetypes.guess_type(source.split("?")[0])
        self._attr_content_type = guessed or "image/png"
        self._attr_image_last_updated = dt_util.utcnow()
        return True

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "active_rule": self._active_rule or "default",
            "source": self._source,
        }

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
        if not path.is_file():
            _LOGGER.error("Image file %s does not exist", path)
            return None
        if not self.hass.config.is_allowed_path(str(path)):
            _LOGGER.error("Path %s is not allowed (see allowlist_external_dirs)", path)
            return None
        try:
            return await self.hass.async_add_executor_job(path.read_bytes)
        except OSError as err:
            _LOGGER.error("Could not read image %s: %s", path, err)
            return None

    def _resolve_path(self, source: str) -> Path:
        if source.startswith(UPLOAD_PREFIX):
            return resolve_upload(self.hass, source)
        if source.startswith("/local/"):
            return Path(self.hass.config.path("www", source[len("/local/"):]))
        path = Path(source)
        if path.is_absolute():
            return path
        return Path(self.hass.config.path(source))
