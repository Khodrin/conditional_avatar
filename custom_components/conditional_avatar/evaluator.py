"""Decides which rule of an avatar is active; shared by all its entities."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import TemplateError
from homeassistant.helpers.event import (
    TrackTemplate,
    TrackTemplateResult,
    async_track_state_change_event,
    async_track_template_result,
    async_track_time_interval,
)
from homeassistant.helpers.template import Template, result_as_boolean

from .conditions import (
    async_build_test,
    async_validate_conditions,
    collect_dependencies,
    rule_conditions,
)
from .const import CONF_RULE_IMAGE, CONF_RULE_NAME, CONF_RULE_TEXT, CONF_RULES

_LOGGER = logging.getLogger(__name__)


@dataclass
class Rule:
    """A rule whose conditions were loaded successfully."""

    name: str
    image: str
    text: str
    test: Callable[[], bool]


class RuleEvaluator:
    """Tracks the first rule whose conditions all pass."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self._entry = entry
        self._title = entry.title
        self._rules: list[Rule] = []
        self._listeners: list[CALLBACK_TYPE] = []
        self.active: Rule | None = None
        self.invalid: list[str] = []

    @property
    def active_name(self) -> str:
        """Name of the active rule, or "default"."""
        return self.active.name if self.active else "default"

    # ----- lifecycle -----------------------------------------------------

    async def async_start(self) -> None:
        """Load the rules, pick the active one and watch for changes."""
        entities: set[str] = set()
        templates: list[Template] = []
        for idx, raw in enumerate(self._entry.options.get(CONF_RULES, [])):
            name = raw.get(CONF_RULE_NAME) or f"rule_{idx + 1}"
            try:
                test = await self._async_build_rule_test(
                    raw, name, entities, templates
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.error(
                    "Skipping rule '%s': invalid conditions (%s)", name, err
                )
                self.invalid.append(name)
                continue
            self._rules.append(
                Rule(name, raw[CONF_RULE_IMAGE], raw.get(CONF_RULE_TEXT, ""), test)
            )

        self.active = self._find_active()

        if entities:
            self._entry.async_on_unload(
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
            self._entry.async_on_unload(tracker.async_remove)
        if self._rules:
            # Covers time/sun/area-target conditions that have no entity to watch.
            self._entry.async_on_unload(
                async_track_time_interval(
                    self.hass, self._handle_tick, timedelta(minutes=1)
                )
            )

    @callback
    def async_add_listener(self, listener: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Call listener whenever another rule becomes active."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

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
                    self.hass, validated, f"{self._title} {name}"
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

    # ----- logic ---------------------------------------------------------

    def _find_active(self) -> Rule | None:
        for rule in self._rules:
            try:
                if rule.test():
                    return rule
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Rule '%s' failed: %s", rule.name, err)
        return None

    @callback
    def _refresh(self) -> None:
        active = self._find_active()
        if active is self.active:
            return
        self.active = active
        _LOGGER.debug("%s: active rule is now %s", self._title, self.active_name)
        for listener in list(self._listeners):
            listener()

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
