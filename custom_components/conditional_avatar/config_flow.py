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
from homeassistant.const import CONF_NAME, MAX_LENGTH_STATE_STATE
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import (
    ConditionSelector,
    FileSelector,
    FileSelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
)

from .const import (
    ALLOWED_EXTENSIONS,
    CONF_DEFAULT_IMAGE,
    CONF_DEFAULT_TEXT,
    CONF_RULE_CONDITIONS,
    CONF_RULE_IMAGE,
    CONF_RULE_NAME,
    CONF_RULE_TEMPLATE,
    CONF_RULE_TEXT,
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


async def _image_and_text_from_input(
    hass: HomeAssistant,
    user_input: dict[str, Any],
    image_key: str,
    text_key: str,
    errors: dict[str, str],
) -> tuple[str | None, str]:
    """Return image reference and text; the image is None if there are errors."""
    text = (user_input.get(text_key) or "").strip()
    if len(text) > MAX_LENGTH_STATE_STATE:
        # Checked first so that no upload is stored for a rejected form.
        errors[text_key] = "text_too_long"
        return None, text
    return await _image_from_input(hass, user_input, image_key, errors), text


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
            image, text = await _image_and_text_from_input(
                self.hass, user_input, CONF_DEFAULT_IMAGE, CONF_DEFAULT_TEXT, errors
            )
            if image:
                return self.async_create_entry(
                    title=user_input[CONF_NAME],
                    data={},
                    options={
                        CONF_DEFAULT_IMAGE: image,
                        CONF_DEFAULT_TEXT: text,
                        CONF_RULES: [],
                    },
                )
        schema = vol.Schema(
            {
                vol.Required(CONF_NAME): TextSelector(),
                vol.Optional(CONF_DEFAULT_IMAGE): TextSelector(),
                vol.Optional(CONF_UPLOAD): _upload_selector(),
                vol.Optional(CONF_DEFAULT_TEXT): TextSelector(),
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
        self._default_text: str = ""
        self._selected: int = 0
        self._draft: dict[str, Any] = {}
        self._editing: bool = False

    @staticmethod
    def _normalise(rule: dict[str, Any]) -> dict[str, Any]:
        """Rule as shown in the editor: one list of conditions."""
        conditions = to_plain(rule.get(CONF_RULE_CONDITIONS) or [])
        template = to_plain(rule.get(CONF_RULE_TEMPLATE) or rule.get("condition") or "")
        if template:
            conditions.append({"condition": "template", "value_template": template})
        return {
            CONF_RULE_NAME: rule.get(CONF_RULE_NAME, ""),
            CONF_RULE_CONDITIONS: conditions,
            CONF_RULE_IMAGE: rule[CONF_RULE_IMAGE],
            CONF_RULE_TEXT: rule.get(CONF_RULE_TEXT, ""),
        }

    def _load(self) -> list[dict[str, str]]:
        if self._rules is None:
            opts = self.config_entry.options
            self._rules = [self._normalise(r) for r in opts.get(CONF_RULES, [])]
            self._default = opts.get(CONF_DEFAULT_IMAGE, "")
            self._default_text = opts.get(CONF_DEFAULT_TEXT, "")
        return self._rules

    @staticmethod
    def _label(i: int, rule: dict[str, str]) -> str:
        return f"{i + 1}. {rule.get(CONF_RULE_NAME) or 'rule'}"

    @staticmethod
    def _result(image: str, text: str) -> str:
        return f'{image}, "{text}"' if text else image

    def _summary(self, highlight: int | None = None) -> str:
        rules = self._load()
        lines = []
        for i, r in enumerate(rules):
            mark = "➡ " if i == highlight else ""
            result = self._result(r[CONF_RULE_IMAGE], r[CONF_RULE_TEXT])
            lines.append(f"{mark}{self._label(i, r)} → {result}")
        lines.append(f"Default → {self._result(self._default, self._default_text)}")
        return "\n".join(lines)

    # ----- autosave --------------------------------------------------------

    def _options(self) -> dict[str, Any]:
        rules = self._load()
        return {
            CONF_DEFAULT_IMAGE: self._default,
            CONF_DEFAULT_TEXT: self._default_text,
            CONF_RULES: rules,
        }

    async def _async_persist(self) -> None:
        """Write the current rules/defaults to the config entry right away."""
        new_options = self._options()

        orphaned = referenced_uploads(self.config_entry.options) - referenced_uploads(
            new_options
        )
        for other in self.hass.config_entries.async_entries(DOMAIN):
            if other.entry_id != self.config_entry.entry_id:
                orphaned -= referenced_uploads(other.options)

        if self.hass.config_entries.async_update_entry(
            self.config_entry, options=new_options
        ):
            # Only delete files once the new options are safely stored.
            await async_delete_uploads(self.hass, orphaned)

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

    # ----- add / edit (step 1: name + conditions, step 2: image + text) ----

    async def _async_rule_basics(
        self,
        step_id: str,
        user_input: dict[str, Any] | None,
        suggested: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            conditions = to_plain(user_input.get(CONF_RULE_CONDITIONS) or [])
            try:
                if not conditions:
                    errors[CONF_RULE_CONDITIONS] = "conditions_required"
                else:
                    await async_validate_conditions(self.hass, conditions)
            except (vol.Invalid, HomeAssistantError):
                errors[CONF_RULE_CONDITIONS] = "invalid_condition"
            if not errors:
                self._draft = {
                    CONF_RULE_NAME: user_input.get(CONF_RULE_NAME, ""),
                    CONF_RULE_CONDITIONS: conditions,
                }
                return await self.async_step_rule_image()

        schema = vol.Schema(
            {
                vol.Optional(CONF_RULE_NAME): TextSelector(),
                vol.Required(CONF_RULE_CONDITIONS): ConditionSelector(),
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
                CONF_RULE_CONDITIONS: rule[CONF_RULE_CONDITIONS],
            },
        )

    async def async_step_rule_image(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        rules = self._load()
        errors: dict[str, str] = {}
        if user_input is not None:
            image, text = await _image_and_text_from_input(
                self.hass, user_input, CONF_RULE_IMAGE, CONF_RULE_TEXT, errors
            )
            if image:
                rule = {
                    **self._draft,
                    CONF_RULE_IMAGE: image,
                    CONF_RULE_TEXT: text,
                }
                if self._editing:
                    rules[self._selected] = rule
                    await self._async_persist()
                    return await self.async_step_rule_menu()
                rules.append(rule)
                await self._async_persist()
                return await self.async_step_init()

        if user_input is None and self._editing:
            suggested: dict[str, Any] | None = {
                CONF_RULE_IMAGE: rules[self._selected][CONF_RULE_IMAGE],
                CONF_RULE_TEXT: rules[self._selected][CONF_RULE_TEXT],
            }
        else:
            suggested = _suggest(user_input)
        schema = vol.Schema(
            {
                vol.Optional(CONF_RULE_IMAGE): TextSelector(),
                vol.Optional(CONF_UPLOAD): _upload_selector(),
                vol.Optional(CONF_RULE_TEXT): TextSelector(),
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
            await self._async_persist()
        return await self.async_step_rule_menu()

    async def async_step_move_down(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        rules = self._load()
        i = self._selected
        if i < len(rules) - 1:
            rules[i + 1], rules[i] = rules[i], rules[i + 1]
            self._selected = i + 1
            await self._async_persist()
        return await self.async_step_rule_menu()

    async def async_step_delete_rule(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        rules = self._load()
        rules.pop(self._selected)
        self._selected = 0
        await self._async_persist()
        return await self.async_step_init()

    # ----- default image and text ------------------------------------------

    async def async_step_default_image(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        self._load()
        errors: dict[str, str] = {}
        if user_input is not None:
            image, text = await _image_and_text_from_input(
                self.hass, user_input, CONF_DEFAULT_IMAGE, CONF_DEFAULT_TEXT, errors
            )
            if image:
                self._default = image
                self._default_text = text
                await self._async_persist()
                return await self.async_step_init()
        schema = vol.Schema(
            {
                vol.Optional(CONF_DEFAULT_IMAGE): TextSelector(),
                vol.Optional(CONF_UPLOAD): _upload_selector(),
                vol.Optional(CONF_DEFAULT_TEXT): TextSelector(),
            }
        )
        return self.async_show_form(
            step_id="default_image",
            data_schema=self.add_suggested_values_to_schema(
                schema,
                _suggest(user_input)
                or {
                    CONF_DEFAULT_IMAGE: self._default,
                    CONF_DEFAULT_TEXT: self._default_text,
                },
            ),
            errors=errors,
        )

    # ----- save ------------------------------------------------------------

    async def async_step_save(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Finish. Everything is already stored; this just closes the dialog."""
        await self._async_persist()
        return self.async_create_entry(data=self._options())
