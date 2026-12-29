"""Constants for Conditional Avatar."""

DOMAIN = "conditional_avatar"

CONF_DEFAULT_IMAGE = "default_image"
CONF_RULES = "rules"
CONF_RULE_NAME = "name"
CONF_RULE_CONDITION = "condition"
CONF_RULE_IMAGE = "image"

CONF_DEFAULT_TEXT = "default_text"
CONF_RULE_TEXT = "text"

CONF_UPLOAD = "upload"
UPLOAD_PREFIX = "upload:"
ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}

CONF_RULE_CONDITIONS = "conditions"  # list of automation-style conditions

CONF_RULE_TEMPLATE = "template"  # optional plain Jinja template condition
