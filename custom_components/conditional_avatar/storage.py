"""Storage helpers for images uploaded through the UI."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Any, Iterable

from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.core import HomeAssistant

from .const import (
    ALLOWED_EXTENSIONS,
    CONF_DEFAULT_IMAGE,
    CONF_RULE_IMAGE,
    CONF_RULES,
    DOMAIN,
    UPLOAD_PREFIX,
)


def upload_dir(hass: HomeAssistant) -> Path:
    """Directory holding uploaded images."""
    return Path(hass.config.path(".storage", DOMAIN))


def resolve_upload(hass: HomeAssistant, ref: str) -> Path:
    """Map 'upload:<name>' to a file path (name sanitised)."""
    return upload_dir(hass) / Path(ref[len(UPLOAD_PREFIX):]).name


def _store(hass: HomeAssistant, file_id: str) -> str:
    dest_dir = upload_dir(hass)
    with process_uploaded_file(hass, file_id) as file_path:
        ext = Path(file_path).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise ValueError(f"Unsupported image type: {ext}")
        dest_dir.mkdir(parents=True, exist_ok=True)
        name = f"{uuid.uuid4().hex}{ext}"
        shutil.copyfile(file_path, dest_dir / name)
    return f"{UPLOAD_PREFIX}{name}"


async def async_store_upload(hass: HomeAssistant, file_id: str) -> str:
    """Persist an uploaded file, return its 'upload:<name>' reference."""
    return await hass.async_add_executor_job(_store, hass, file_id)


def referenced_uploads(options: dict[str, Any] | None) -> set[str]:
    """All uploaded file names referenced by one entry's options."""
    options = options or {}
    refs = [options.get(CONF_DEFAULT_IMAGE, "")]
    refs += [r.get(CONF_RULE_IMAGE, "") for r in options.get(CONF_RULES, [])]
    return {r[len(UPLOAD_PREFIX):] for r in refs if r.startswith(UPLOAD_PREFIX)}


def _delete(directory: Path, names: Iterable[str]) -> None:
    for name in names:
        (directory / Path(name).name).unlink(missing_ok=True)


async def async_delete_uploads(hass: HomeAssistant, names: Iterable[str]) -> None:
    names = list(names)
    if names:
        await hass.async_add_executor_job(_delete, upload_dir(hass), names)
