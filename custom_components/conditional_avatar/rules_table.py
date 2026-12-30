"""Rules table and pictures of the options dialog."""

from __future__ import annotations

import base64
import hashlib
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any
from xml.sax.saxutils import quoteattr

import voluptuous as vol
from aiohttp import web

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import (
    KEY_HASS,
    KEY_HASS_USER,
    HomeAssistantView,
    StaticPathConfig,
)
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers.selector import Selector
from homeassistant.loader import async_get_integration

from .const import (
    CONF_DEFAULT_IMAGE,
    CONF_RULE_IMAGE,
    CONF_RULE_NAME,
    CONF_RULE_TEXT,
    CONF_RULES,
    DOMAIN,
)
from .loader import async_load_image

ACTION_EDIT = "edit"
ACTION_MOVE_UP = "move_up"
ACTION_MOVE_DOWN = "move_down"
ACTION_DELETE = "delete"

_SCRIPT_URL = f"/{DOMAIN}/rules-table.js"
_SCRIPT_PATH = Path(__file__).parent / "www" / "rules-table.js"
_PICTURE_URL = f"/api/{DOMAIN}/rule_picture/{{entry_id}}/{{key}}"
_DEFAULT_KEY = "default"


async def async_setup_rules_table(hass: HomeAssistant) -> None:
    """Make the table's script and pictures available to the frontend."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(_SCRIPT_URL, str(_SCRIPT_PATH), False)]
    )
    hass.http.register_view(RulePictureView())
    # The version makes browsers fetch the script again after an update.
    integration = await async_get_integration(hass, DOMAIN)
    add_extra_js_url(hass, f"{_SCRIPT_URL}?v={integration.version}")


def _picture_key(image: str) -> str:
    return hashlib.sha256(image.encode()).hexdigest()[:32]


def _signed_url(hass: HomeAssistant, entry_id: str, key: str) -> str:
    return async_sign_path(
        hass, _PICTURE_URL.format(entry_id=entry_id, key=key), timedelta(hours=1)
    )


def signed_thumbnail_url(hass: HomeAssistant, entry_id: str) -> str:
    """URL under which the dialog can show the default picture."""
    return _signed_url(hass, entry_id, _DEFAULT_KEY)


def _thumbnail(data: bytes, content_type: str) -> bytes:
    """Fit a picture into a small SVG.

    Dialog descriptions show pictures at their own size, whatever size the
    <img> asks for, so a photo would fill the whole dialog.
    """
    href = f"data:{content_type};base64,{base64.b64encode(data).decode()}"
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96">'
        '<image width="96" height="96" preserveAspectRatio="xMinYMid"'
        f" href={quoteattr(href)}/></svg>"
    ).encode()


class RulePictureView(HomeAssistantView):
    """Serves an avatar's default and rule pictures (uploads have no URL)."""

    url = _PICTURE_URL
    name = f"api:{DOMAIN}:rule_picture"

    async def get(self, request: web.Request, entry_id: str, key: str) -> web.Response:
        if not request[KEY_HASS_USER].is_admin:
            raise Unauthorized
        hass = request.app[KEY_HASS]
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        if key == _DEFAULT_KEY:
            image = entry.options.get(CONF_DEFAULT_IMAGE)
        else:
            images = (rule[CONF_RULE_IMAGE] for rule in entry.options.get(CONF_RULES, []))
            image = next((i for i in images if _picture_key(i) == key), None)
        if not image or not (loaded := await async_load_image(hass, image)):
            return web.Response(status=HTTPStatus.NOT_FOUND)
        data, content_type = loaded
        if key == _DEFAULT_KEY:
            data, content_type = _thumbnail(data, content_type), "image/svg+xml"
        return web.Response(
            body=data,
            content_type=content_type,
            # Scripts inside an SVG must not run if opened directly.
            headers={"Content-Security-Policy": "sandbox"},
        )


class RulesTableSelector(Selector):
    """Form field showing the rules; its value is the chosen menu action."""

    selector_type = "conditional_avatar_rules"
    CONFIG_SCHEMA = vol.Schema({vol.Required("rules"): [dict]})
    _VALUE_SCHEMA = vol.Schema(
        {
            vol.Required("action"): vol.In(
                [ACTION_EDIT, ACTION_MOVE_UP, ACTION_MOVE_DOWN, ACTION_DELETE]
            ),
            vol.Required("index"): vol.All(int, vol.Range(min=0)),
        }
    )

    def __init__(
        self, hass: HomeAssistant, entry_id: str, rules: list[dict[str, Any]]
    ) -> None:
        super().__init__(
            {
                "rules": [
                    {
                        CONF_RULE_NAME: rule[CONF_RULE_NAME] or f"rule_{i + 1}",
                        CONF_RULE_TEXT: rule[CONF_RULE_TEXT],
                        "picture": _signed_url(
                            hass, entry_id, _picture_key(rule[CONF_RULE_IMAGE])
                        ),
                    }
                    for i, rule in enumerate(rules)
                ]
            }
        )
        self._count = len(rules)

    def __call__(self, data: Any) -> dict[str, Any]:
        """Validate the submitted action."""
        value = self._VALUE_SCHEMA(data)
        if value["index"] >= self._count:
            raise vol.Invalid("Unknown rule")
        return value
