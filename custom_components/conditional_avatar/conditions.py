"""Turn UI-defined (automation-style) conditions into runnable checks."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import condition
from homeassistant.helpers.template import Template

from .const import CONF_RULE_CONDITION, CONF_RULE_CONDITIONS

_LOGGER = logging.getLogger(__name__)


def rule_conditions(rule: dict[str, Any]) -> list[dict[str, Any]]:
    """Return a rule's conditions, upgrading the legacy single-template form."""
    conditions = rule.get(CONF_RULE_CONDITIONS)
    if conditions:
        return list(conditions)
    legacy = rule.get(CONF_RULE_CONDITION)
    if legacy:
        return [{"condition": "template", "value_template": legacy}]
    return []


async def async_validate_conditions(
    hass: HomeAssistant, conditions: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Validate raw condition configs (raises on invalid)."""
    return [
        await condition.async_validate_condition_config(hass, cfg)
        for cfg in conditions
    ]


async def async_build_test(
    hass: HomeAssistant, validated: list[dict[str, Any]], name: str
) -> Callable[[], bool]:
    """Build a function returning True when ALL conditions pass."""
    test = await condition.async_conditions_from_config(
        hass, validated, _LOGGER, name
    )
    return lambda: bool(test(None))


def collect_dependencies(
    configs: list[Any], entities: set[str], templates: list[Template]
) -> None:
    """Find entities/templates a condition depends on (for live updates)."""
    for cfg in configs:
        if not isinstance(cfg, dict):
            continue
        kind = cfg.get("condition")
        if kind in ("and", "or", "not"):
            collect_dependencies(cfg.get("conditions", []), entities, templates)
            continue
        if kind == "template":
            tpl = cfg.get("value_template")
            if isinstance(tpl, Template):
                templates.append(tpl)
            continue
        for source in (cfg, cfg.get("target") or {}):
            ids = source.get("entity_id")
            if isinstance(ids, str):
                ids = [ids]
            if isinstance(ids, (list, tuple, set)):
                entities.update(i for i in ids if isinstance(i, str))
