"""Turn UI-defined (automation-style) conditions into runnable checks."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import time, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import condition, config_validation as cv
from homeassistant.helpers.template import Template

from .const import CONF_RULE_CONDITION, CONF_RULE_CONDITIONS, CONF_RULE_TEMPLATE

_LOGGER = logging.getLogger(__name__)


def to_plain(value: Any) -> Any:
    """Convert validated condition data back into JSON-safe plain data.

    The condition selector returns *validated* configs, in which templates are
    Template objects, "for:" is a timedelta and times are time objects. None of
    that can be stored in options or sent to the frontend, so turn it back into
    the form the editor itself produces.
    """
    if isinstance(value, Template):
        return value.template
    if isinstance(value, Mapping):
        return {str(k): to_plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [to_plain(v) for v in value]
    if isinstance(value, timedelta):
        total = value.total_seconds()
        seconds = total % 60
        return {
            "hours": int(total // 3600),
            "minutes": int(total % 3600 // 60),
            "seconds": int(seconds) if seconds == int(seconds) else seconds,
        }
    if isinstance(value, time):
        return value.isoformat()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def rule_conditions(rule: dict[str, Any]) -> list[dict[str, Any]]:
    """All conditions of a rule: editor conditions plus the plain template.

    The legacy single-template key ("condition") is treated like "template".
    """
    conditions = to_plain(list(rule.get(CONF_RULE_CONDITIONS) or []))
    template = rule.get(CONF_RULE_TEMPLATE) or rule.get(CONF_RULE_CONDITION)
    if template:
        conditions.append(
            {"condition": "template", "value_template": to_plain(template)}
        )
    return conditions


async def async_validate_conditions(
    hass: HomeAssistant, conditions: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Validate raw (plain) condition configs and return runnable ones.

    Two steps, exactly like automations do: the config schema first (this is
    what turns template strings into Template objects, "for" into timedelta,
    ...), then the condition platform validation. Raises on invalid input.
    """
    schema_checked = cv.CONDITIONS_SCHEMA(conditions)
    return [
        await condition.async_validate_condition_config(hass, cfg)
        for cfg in schema_checked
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
