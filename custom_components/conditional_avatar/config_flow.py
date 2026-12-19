"""Config and options flow for Conditional Avatar."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, TemplateError
from homeassistant.helpers.selector import (
    ConditionSelector,
    FileSelector,
    FileSelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TemplateSelector,
    TemplateSelectorConfig,
    TextSelector,
)
from homeassistant.helpers.template import Template

from .const import (
    ALLOWED_EXTENSIONS,
    CONF_DEFAULT_IMAGE,
    CONF_RULE_CONDITIONS,
    CONF_RULE_IMAGE,
    CONF_RULE_NAME,
    CONF_RULE_TEMPLATE,
    CONF_RULES,
    CONF_UPLOAD,
    DOMAIN,
)
from .conditions import async_validate_conditions, to_plain
from .storage import async_delete_uploads, async_store_upload, referenced_uploads

_ACCEPT = ",".join(sorted(ALLOWED_EXTENSIONS))


def _upload_selector() -> FileSelector:
    return FileSelector(FileSelectorConfig(accept=_ACCEPT))


async def _image_from_input(
    hass: HomeAssistant,
    user_input: dict[str, Any],
    text_key: str,
    errors: dict[str, str],
) -> str | None:
    """Return the image reference: an upload wins over the text field."""
    if user_input.get(CONF_UPLOAD):
        try:
            return await async_store_upload(hass, user_input[CONF_UPLOAD])
        except (ValueError, OSError):
            errors[CONF_UPLOAD] = "invalid_image"
            return None
    image = (user_input.get(text_key) or "").strip()
    if not image:
        errors[text_key] = "image_required"
        return None
    return image


def _suggest(user_input: dict[str, Any] | None) -> dict[str, Any] | None:
    if user_input is None:
        return None
    return {k: v for k, v in user_input.items() if k != CONF_UPLOAD}


class ConditionalAvatarConfigFlow(ConfigFlow, domain=DOMAIN):
    """Create a new avatar."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            image = await _image_from_input(
                self.hass, user_input, CONF_DEFAULT_IMAGE, errors
            )
            if image:
                return self.async_create_entry(
                    title=user_input[CONF_NAME],
                    data={},
                    options={CONF_DEFAULT_IMAGE: image, CONF_RULES: []},
                )
        schema = vol.Schema(
            {
                vol.Required(CONF_NAME): TextSelector(),
                vol.Optional(CONF_DEFAULT_IMAGE): TextSelector(),
                vol.Optional(CONF_UPLOAD): _upload_selector(),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                schema, _suggest(user_input)
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return ConditionalAvatarOptionsFlow()


class ConditionalAvatarOptionsFlow(OptionsFlow):
    """Manage the rules of an avatar."""

    def __init__(self) -> None:
        self._rules: list[dict[str, str]] | None = None
        self._default: str = ""
        self._selected: int = 0
        self._draft: dict[str, Any] = {}
        self._editing: bool = False

    def _load(self) -> list[dict[str, str]]:
        if self._rules is None:
            opts = self.config_entry.options
            self._rules = [
                {
                    CONF_RULE_NAME: r.get(CONF_RULE_NAME, ""),
                    CONF_RULE_TEMPLATE: to_plain(
                        r.get(CONF_RULE_TEMPLATE) or r.get("condition") or ""
                    ),
                    CONF_RULE_CONDITIONS: to_plain(r.get(CONF_RULE_CONDITIONS) or []),
                    CONF_RULE_IMAGE: r[CONF_RULE_IMAGE],
                }
                for r in opts.get(CONF_RULES, [])
            ]
            self._default = opts.get(CONF_DEFAULT_IMAGE, "")
        return self._rules

    @staticmethod
    def _label(i: int, rule: dict[str, str]) -> str:
        return f"{i + 1}. {rule.get(CONF_RULE_NAME) or 'rule'}"

    def _summary(self, highlight: int | None = None) -> str:
        rules = self._load()
        lines = []
        for i, r in enumerate(rules):
            mark = "➡ " if i == highlight else ""
            lines.append(f"{mark}{self._label(i, r)} → {r[CONF_RULE_IMAGE]}")
        lines.append(f"Default → {self._default}")
        return "\n".join(lines)

    # ----- main menu -----------------------------------------------------

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        rules = self._load()
        menu = ["add_rule"]
        if rules:
            menu.append("manage_rule")
        menu += ["default_image", "save"]
        return self.async_show_menu(
            step_id="init",
            menu_options=menu,
            description_placeholders={"rules": self._summary()},
        )

    # ----- add / edit -------------------------------------------------------
    # step 1: name + plain template | step 2: visual conditions | step 3: image

    async def _async_rule_basics(
        self,
        step_id: str,
        user_input: dict[str, Any] | None,
        suggested: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            template = (user_input.get(CONF_RULE_TEMPLATE) or "").strip()
            if template:
                try:
                    Template(template, self.hass).ensure_valid()
                except TemplateError:
                    errors[CONF_RULE_TEMPLATE] = "invalid_template"
            if not errors:
                self._draft = {
                    CONF_RULE_NAME: user_input.get(CONF_RULE_NAME, ""),
                    CONF_RULE_TEMPLATE: template,
                }
                return await self.async_step_rule_conditions()

        schema = vol.Schema(
            {
                vol.Optional(CONF_RULE_NAME): TextSelector(),
                vol.Optional(CONF_RULE_TEMPLATE): TemplateSelector(
                    TemplateSelectorConfig()
                ),
            }
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or suggested
            ),
            errors=errors,
        )

    async def async_step_add_rule(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        self._load()
        self._editing = False
        return await self._async_rule_basics("add_rule", user_input, None)

    async def async_step_edit_rule(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        rules = self._load()
        self._editing = True
        rule = rules[self._selected]
        return await self._async_rule_basics(
            "edit_rule",
            user_input,
            {
                CONF_RULE_NAME: rule.get(CONF_RULE_NAME, ""),
                CONF_RULE_TEMPLATE: rule.get(CONF_RULE_TEMPLATE, ""),
            },
        )

    async def async_step_rule_conditions(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        rules = self._load()
        errors: dict[str, str] = {}
        if user_input is not None:
            conditions = to_plain(user_input.get(CONF_RULE_CONDITIONS) or [])
            if not conditions and not self._draft.get(CONF_RULE_TEMPLATE):
                errors[CONF_RULE_CONDITIONS] = "conditions_required"
            elif conditions:
                try:
                    await async_validate_conditions(self.hass, conditions)
                except (vol.Invalid, HomeAssistantError):
                    errors[CONF_RULE_CONDITIONS] = "invalid_condition"
            if not errors:
                self._draft[CONF_RULE_CONDITIONS] = conditions
                return await self.async_step_rule_image()

        if user_input is None and self._editing:
            suggested: dict[str, Any] | None = {
                CONF_RULE_CONDITIONS: rules[self._selected][CONF_RULE_CONDITIONS]
            }
        else:
            suggested = user_input
        schema = vol.Schema({vol.Optional(CONF_RULE_CONDITIONS): ConditionSelector()})
        return self.async_show_form(
            step_id="rule_conditions",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

    async def async_step_rule_image(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        rules = self._load()
        errors: dict[str, str] = {}
        if user_input is not None:
            image = await _image_from_input(
                self.hass, user_input, CONF_RULE_IMAGE, errors
            )
            if image:
                rule = {**self._draft, CONF_RULE_IMAGE: image}
                if self._editing:
                    rules[self._selected] = rule
                    return await self.async_step_rule_menu()
                rules.append(rule)
                return await self.async_step_init()

        if user_input is None and self._editing:
            suggested: dict[str, Any] | None = {
                CONF_RULE_IMAGE: rules[self._selected][CONF_RULE_IMAGE]
            }
        else:
            suggested = _suggest(user_input)
        schema = vol.Schema(
            {
                vol.Optional(CONF_RULE_IMAGE): TextSelector(),
                vol.Optional(CONF_UPLOAD): _upload_selector(),
            }
        )
        return self.async_show_form(
            step_id="rule_image",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

    # ----- manage a single rule (reorder / edit / delete) ------------------

    async def async_step_manage_rule(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        rules = self._load()
        if user_input is not None:
            self._selected = int(user_input["rule"])
            return await self.async_step_rule_menu()
        options = [
            SelectOptionDict(value=str(i), label=self._label(i, r))
            for i, r in enumerate(rules)
        ]
        return self.async_show_form(
            step_id="manage_rule",
            data_schema=vol.Schema(
                {
                    vol.Required("rule", default=str(self._selected)): SelectSelector(
                        SelectSelectorConfig(options=options)
                    )
                }
            ),
        )

    async def async_step_rule_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        rules = self._load()
        idx = self._selected
        menu = ["edit_rule"]
        if idx > 0:
            menu.append("move_up")
        if idx < len(rules) - 1:
            menu.append("move_down")
        menu += ["delete_rule", "init"]
        return self.async_show_menu(
            step_id="rule_menu",
            menu_options=menu,
            description_placeholders={
                "rule": self._label(idx, rules[idx]),
                "rules": self._summary(highlight=idx),
            },
        )

    async def async_step_move_up(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        rules = self._load()
        i = self._selected
        if i > 0:
            rules[i - 1], rules[i] = rules[i], rules[i - 1]
            self._selected = i - 1
        return await self.async_step_rule_menu()

    async def async_step_move_down(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        rules = self._load()
        i = self._selected
        if i < len(rules) - 1:
            rules[i + 1], rules[i] = rules[i], rules[i + 1]
            self._selected = i + 1
        return await self.async_step_rule_menu()

    async def async_step_delete_rule(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        rules = self._load()
        rules.pop(self._selected)
        self._selected = 0
        return await self.async_step_init()

    # ----- default image ---------------------------------------------------

    async def async_step_default_image(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        self._load()
        errors: dict[str, str] = {}
        if user_input is not None:
            image = await _image_from_input(
                self.hass, user_input, CONF_DEFAULT_IMAGE, errors
            )
            if image:
                self._default = image
                return await self.async_step_init()
        schema = vol.Schema(
            {
                vol.Optional(CONF_DEFAULT_IMAGE): TextSelector(),
                vol.Optional(CONF_UPLOAD): _upload_selector(),
            }
        )
        return self.async_show_form(
            step_id="default_image",
            data_schema=self.add_suggested_values_to_schema(
                schema, _suggest(user_input) or {CONF_DEFAULT_IMAGE: self._default}
            ),
            errors=errors,
        )

    # ----- save ------------------------------------------------------------

    async def async_step_save(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        rules = self._load()
        new_options = {CONF_DEFAULT_IMAGE: self._default, CONF_RULES: rules}

        # Delete uploads this entry no longer uses (and nobody else does).
        orphaned = referenced_uploads(self.config_entry.options) - referenced_uploads(
            new_options
        )
        for other in self.hass.config_entries.async_entries(DOMAIN):
            if other.entry_id != self.config_entry.entry_id:
                orphaned -= referenced_uploads(other.options)
        await async_delete_uploads(self.hass, orphaned)

        return self.async_create_entry(data=new_options)
