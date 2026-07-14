"""Configuration-driven evidence redaction."""

from __future__ import annotations

from copy import deepcopy
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bdd_framework.config.models import RedactionConfig
from bdd_framework.config.workspace import WorkspaceConfig, load_workspace_config


_URL_PATTERN = re.compile(r"https?://[^\s<>'\"]+")
REDACTED = "***REDACTED***"


def _config(
    config: RedactionConfig | None = None,
    workspace: WorkspaceConfig | None = None,
) -> RedactionConfig:
    return config or (workspace or load_workspace_config()).model.security.redaction


def redact_data(
    value: Any,
    extra_sensitive_keys: set[str] | None = None,
    *,
    config: RedactionConfig | None = None,
    workspace: WorkspaceConfig | None = None,
) -> Any:
    config = _config(config, workspace)
    keys = {item.lower() for item in config.keys} | {item.lower() for item in (extra_sensitive_keys or set())}
    query = {item.lower() for item in config.query_parameters}
    return _redact(deepcopy(value), keys, query, config.mask, config.max_text_length)


def _redact(value: Any, keys: set[str], query: set[str], mask: str, limit: int) -> Any:
    if isinstance(value, dict):
        return {
            key: mask if _is_sensitive_key(str(key).strip().lower(), keys) else _redact(item, keys, query, mask, limit)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        return [_redact(item, keys, query, mask, limit) for item in value]
    if isinstance(value, bytes):
        return f"<binary:{len(value)} bytes>"
    if isinstance(value, BaseException):
        return _redact_text(str(value), keys, query, mask, limit)
    if isinstance(value, str):
        return _redact_text(value, keys, query, mask, limit)
    return value


def _redact_text(text: str, keys: set[str], query: set[str], mask: str, limit: int) -> str:
    text = _URL_PATTERN.sub(lambda match: _redact_url(match.group(0), keys | query, mask), text)
    return text if len(text) <= limit else text[:limit] + f"…<truncated:{len(text) - limit}>"


def _is_sensitive_key(key: str, sensitive: set[str]) -> bool:
    if key in sensitive:
        return True
    normalized = key.replace("-", "_")
    return any(part in normalized for part in ("password", "passwd", "secret", "authorization", "access_token", "api_key"))


def _redact_url(url: str, sensitive: set[str], mask: str) -> str:
    trailing = ""
    while url and url[-1] in ".,;:)]}":
        trailing = url[-1] + trailing
        url = url[:-1]
    parts = urlsplit(url)
    netloc = parts.netloc
    if "@" in netloc:
        _, host = netloc.rsplit("@", 1)
        netloc = f"{mask}@{host}"
    query = _redact_parameters(parts.query, sensitive, mask)
    fragment = (
        _redact_parameters(parts.fragment, sensitive, mask)
        if "=" in parts.fragment
        else parts.fragment
    )
    return urlunsplit((parts.scheme, netloc, parts.path, query, fragment)) + trailing


def _redact_parameters(value: str, sensitive: set[str], mask: str) -> str:
    parameters = [
        (key, mask if _is_sensitive_key(key.lower(), sensitive) else value)
        for key, value in parse_qsl(value, keep_blank_values=True)
    ]
    return urlencode(parameters, safe="*")
