"""Read role settings only when opening a live client."""

import json
import os
import re

_RESERVED = {"model", "messages", "max_tokens", "stream", "n", "max_completion_tokens"}


def validate_options(options: object, name: str = "OPTIONS") -> None:
    """Keep the request and its spending limit under the client's control."""
    if not isinstance(options, dict) or options.keys() & _RESERVED:
        raise ValueError(f"Invalid or reserved fields in {name}")


def _required(name: str) -> str:
    value = os.getenv(name)
    if not value or not value.strip():
        raise ValueError(f"Missing {name}")
    return value


def _api_key(setting: str) -> str:
    # A pasted key can look like a variable name. Never echo either value.
    name = _required(setting)
    if not re.fullmatch(r"[A-Z_][A-Z0-9_]*", name):
        raise ValueError(f"Invalid variable name in {setting}")
    key = os.getenv(name)
    if not key or not key.strip():
        raise ValueError(f"The variable named by {setting} is not set")
    return key


def llm_settings(role: str) -> dict:
    """Resolve the key indirectly so each role can choose its provider."""
    prefix = f"ATLAS_{role.upper()}_"
    name = prefix + "OPTIONS"
    try:
        options = json.loads(os.getenv(name, "{}"))
    except ValueError:
        raise ValueError(f"Invalid JSON in {name}") from None
    validate_options(options, name)
    return dict(
        base_url=_required(prefix + "BASE_URL"),
        model=_required(prefix + "MODEL"),
        api_key=_api_key(prefix + "API_KEY_ENV"),
        options=options,
    )
