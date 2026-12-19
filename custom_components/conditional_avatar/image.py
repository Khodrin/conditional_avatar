"""Image entity whose picture changes depending on conditions."""

from __future__ import annotations

import logging
import mimetypes
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from homeassistant.components.image import ImageEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import (
    TrackTemplate,
    TrackTemplateResult,
    async_track_state_change_event,
    async_track_template_result,
    async_track_time_interval,
)
from homeassistant.exceptions import TemplateError
from homeassistant.helpers.template import Template, result_as_boolean
from homeassistant.util import dt as dt_util

from .conditions import (
    async_build_test,
    async_validate_conditions,
    collect_dependencies,
    rule_conditions,
)
from .const import (
    CONF_DEFAULT_IMAGE,
    CONF_RULE_IMAGE,
    CONF_RULE_NAME,
    CONF_RULES,
    DOMAIN,
    UPLOAD_PREFIX,
)
from .storage import resolve_upload

_LOGGER = logging.getLogger(__name__)


@dataclass
class _Rule:
    name: str
    image: str
    test: Callable[[], bool]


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
        self._entry = entry
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            entry_type=DeviceEntryType.SERVICE,
        )
        self._default: str = entry.options.get(
            CONF_DEFAULT_IMAGE, entry.data.get(CONF_DEFAULT_IMAGE, "")
        )
        self._raw_rules: list[dict[str, Any]] = list(
            entry.options.get(CONF_RULES, [])
        )
        self._rules: list[_Rule] = []
        self._invalid: list[str] = []
        self._source: str = ""
        self._active_rule: str | None = None
        self._cache: tuple[str, bytes] | None = None
        self._attr_content_type = "image/png"

    # ----- lifecycle -----------------------------------------------------

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()

        entities: set[str] = set()
        templates: list[Template] = []
        for idx, raw in enumerate(self._raw_rules):
            name = raw.get(CONF_RULE_NAME) or f"rule_{idx + 1}"
            try:
                test = await self._async_build_rule_test(
                    raw, name, entities, templates
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.error(
                    "Skipping rule '%s': invalid conditions (%s)", name, err
                )
                self._invalid.append(name)
                continue
            self._rules.append(_Rule(name, raw[CONF_RULE_IMAGE], test))

        self._evaluate()

        if entities:
            self.async_on_remove(
                async_track_state_change_event(
                    self.hass, sorted(entities), self._handle_state_event
                )
            )
        if templates:
            tracker = async_track_template_result(
                self.hass,
                [TrackTemplate(tpl, None) for tpl in templates],
                self._handle_template_update,
            )
            self.async_on_remove(tracker.async_remove)
        if self._rules:
            # Covers time/sun/area-target conditions that have no entity to watch.
            self.async_on_remove(
                async_track_time_interval(
                    self.hass, self._handle_tick, timedelta(minutes=1)
                )
            )

    async def _async_build_rule_test(
        self,
        raw: dict[str, Any],
        name: str,
        entities: set[str],
        templates: list[Template],
    ) -> Callable[[], bool]:
        """Build one function that is True when all of a rule's conditions pass.

        Plain template conditions are evaluated directly (independent of Home
        Assistant's internal condition API); every other condition type goes
        through Home Assistant's own condition machinery.
        """
        conditions = rule_conditions(raw)
        if not conditions:
            raise ValueError("rule has no conditions")

        tests: list[Callable[[], bool]] = []
        others: list[dict[str, Any]] = []
        for cfg in conditions:
            if cfg.get("condition") == "template" and isinstance(
                cfg.get("value_template"), str
            ):
                template = Template(cfg["value_template"], self.hass)
                template.ensure_valid()
                templates.append(template)
                tests.append(self._template_test(template, name))
            else:
                others.append(cfg)

        if others:
            validated = await async_validate_conditions(self.hass, others)
            collect_dependencies(validated, entities, templates)
            tests.append(
                await async_build_test(
                    self.hass, validated, f"{self.entity_id} {name}"
                )
            )
        return lambda: all(test() for test in tests)

    @staticmethod
    def _template_test(template: Template, name: str) -> Callable[[], bool]:
        def _test() -> bool:
            try:
                return bool(
                    result_as_boolean(template.async_render(parse_result=False))
                )
            except TemplateError as err:
                _LOGGER.warning("Template of rule '%s' failed: %s", name, err)
                return False

        return _test

    @callback
    def _refresh(self) -> None:
        if self._evaluate():
            self.async_write_ha_state()

    @callback
    def _handle_state_event(self, event: Event[EventStateChangedData]) -> None:
        self._refresh()

    @callback
    def _handle_template_update(
        self,
        event: Event[EventStateChangedData] | None,
        updates: list[TrackTemplateResult],
    ) -> None:
        self._refresh()

    @callback
    def _handle_tick(self, now: datetime) -> None:
        self._refresh()

    # ----- logic ---------------------------------------------------------

    @callback
    def _evaluate(self) -> bool:
        """Pick the image. Returns True if the picture changed."""
        source, active = self._default, None
        for rule in self._rules:
            try:
                passed = rule.test()
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Rule '%s' failed: %s", rule.name, err)
                continue
            if passed:
                source, active = rule.image, rule.name
                break

        self._active_rule = active
        if source == self._source:
            return False

        self._source = source
        self._cache = None
        ext = os.path.splitext(source.split("?")[0])[1]
        guessed = mimetypes.guess_type(f"image{ext}")[0] if ext else None
        self._attr_content_type = guessed or "image/png"
        self._attr_image_last_updated = dt_util.utcnow()
        _LOGGER.debug(
            "%s: now showing %s (%s)", self.entity_id, source, active or "default"
        )
        return True

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {
            "active_rule": self._active_rule or "default",
            "source": self._source,
        }
        if self._invalid:
            attrs["invalid_rules"] = self._invalid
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
