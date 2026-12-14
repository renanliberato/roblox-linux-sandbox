"""Strip secrets and signed URLs from text that may be printed."""

from __future__ import annotations

import os
import re

COOKIE_ENVS = ("ROBLOSECURITY", "ROBLOX_SECURITY", "ROBLOX_COOKIE")
_URL = re.compile(r"https?://\S+")


def cookie_env_set() -> str | None:
    """Name of a Roblox cookie variable if one is set. The value is not returned."""
    for name in COOKIE_ENVS:
        if os.environ.get(name):
            return name
    return None


def redact(text: str, key: str = "") -> str:
    if key:
        text = text.replace(key, "[REDACTED]")
    return _URL.sub("[url]", text)
