"""Load the bytes of an image source (URL, path or upload)."""

from __future__ import annotations

import logging
import mimetypes
import os
from pathlib import Path

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import UPLOAD_PREFIX
from .storage import resolve_upload

_LOGGER = logging.getLogger(__name__)


def guess_content_type(source: str) -> str:
    """Content type according to the file extension."""
    ext = os.path.splitext(source.split("?")[0])[1]
    guessed = mimetypes.guess_type(f"image{ext}")[0] if ext else None
    return guessed or "image/png"


async def async_load_image(
    hass: HomeAssistant, source: str
) -> tuple[bytes, str] | None:
    """Return content and content type, or None (logged) if it can't be loaded."""
    content_type = guess_content_type(source)
    if source.startswith(("http://", "https://")):
        try:
            session = async_get_clientsession(hass)
            async with session.get(source, timeout=10) as resp:
                resp.raise_for_status()
                ctype = resp.headers.get("Content-Type", "").split(";")[0]
                if ctype.startswith("image/"):
                    content_type = ctype
                return await resp.read(), content_type
        except Exception as err:  # noqa: BLE001
            _LOGGER.error("Could not fetch image %s: %s", source, err)
            return None

    path = _resolve_path(hass, source)
    trusted = source.startswith(UPLOAD_PREFIX)  # our own storage folder
    try:
        data = await hass.async_add_executor_job(_read_file, hass, path, trusted)
    except OSError as err:
        _LOGGER.error("Could not read image %s: %s", path, err)
        return None
    return data, content_type


def _read_file(hass: HomeAssistant, path: Path, trusted: bool) -> bytes:
    # Uploads live in .storage/ which is NOT on HA's external-path
    # allowlist, so only user-supplied paths are checked against it.
    if not trusted and not hass.config.is_allowed_path(str(path)):
        raise PermissionError(
            "path is not allowed - put the file in <config>/www "
            "(use /local/...) or add its folder to allowlist_external_dirs"
        )
    return path.read_bytes()


def _resolve_path(hass: HomeAssistant, source: str) -> Path:
    if source.startswith(UPLOAD_PREFIX):
        return resolve_upload(hass, source)
    if source.startswith("/local/"):
        return Path(hass.config.path("www", source[len("/local/"):]))
    path = Path(source)
    if path.is_absolute():
        return path
    return Path(hass.config.path(source))
