"""Configuration-driven evidence redaction."""

from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bdd_framework.config.models import RedactionConfig
from bdd_framework.config.workspace import WorkspaceConfig, load_workspace_config


_URL_PATTERN = re.compile(r"https?://[^\s<>'\"]+")
_QUOTED_KEY_VALUE_PATTERN = re.compile(
    r"(?P<prefix>(?P<key_quote>['\"]?)(?P<key>[A-Za-z_][A-Za-z0-9_-]*)(?P=key_quote)\s*[:=]\s*)"
    r"(?P<value_quote>['\"])(?P<value>.*?)(?P=value_quote)"
)
_YAML_KEY_VALUE_PATTERN = re.compile(
    r"(?m)(?P<prefix>^[ \t-]*(?P<key>[A-Za-z_][A-Za-z0-9_-]*)\s*:\s*)"
    r"(?P<value>[^\r\n]+)$"
)
_UNQUOTED_KEY_VALUE_PATTERN = re.compile(
    r"(?P<prefix>\b(?P<key>[A-Za-z_][A-Za-z0-9_-]*)\s*[:=]\s*)"
    r"(?P<value>[^\s,;\]\[{}]+)"
)
_AUTHORIZATION_VALUE_PATTERN = re.compile(
    r"(?i)(?P<prefix>\b(?:authorization|proxy-authorization)\s*[:=]\s*)"
    r"(?P<value>(?:bearer|basic)\s+[^\s,;]+)"
)
_CLI_SECRET_PATTERN = re.compile(
    r"(?i)(?P<prefix>--(?:password|passwd|token|secret|api-key)\s+)(?P<value>[^\s]+)"
)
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
    keys = {_normalize_key(item) for item in config.keys} | {
        _normalize_key(item) for item in (extra_sensitive_keys or set())
    }
    query = {_normalize_key(item) for item in config.query_parameters}
    return _redact(deepcopy(value), keys, query, config.mask, config.max_text_length)


def redact_response_body(
    value: Any,
    *,
    config: RedactionConfig | None = None,
    workspace: WorkspaceConfig | None = None,
) -> Any:
    """Apply response-evidence retention, binary, size, and redaction policy."""
    resolved = _config(config, workspace)
    if not resolved.include_response_body:
        return None
    if isinstance(value, bytes):
        return {
            "_binary": True,
            "bytes": len(value),
            "sha256": sha256(value).hexdigest(),
        }
    redacted = redact_data(value, config=resolved)
    encoded = json.dumps(
        redacted,
        ensure_ascii=False,
        sort_keys=True,
        default=str,
        separators=(",", ":"),
    ).encode("utf-8")
    if len(encoded) <= resolved.max_response_body_bytes:
        return redacted
    return {
        "_truncated": True,
        "redacted_bytes": len(encoded),
        "redacted_sha256": sha256(encoded).hexdigest(),
    }


def contains_unredacted_sensitive_data(
    value: Any,
    *,
    config: RedactionConfig | None = None,
    workspace: WorkspaceConfig | None = None,
) -> bool:
    """Return whether structured persisted evidence still contains a sensitive value."""
    resolved = _config(config, workspace)
    keys = {_normalize_key(item) for item in resolved.keys}

    def visit(item: Any) -> bool:
        if isinstance(item, dict):
            for key, child in item.items():
                if _is_sensitive_key(str(key), keys):
                    if child not in (None, "", resolved.mask):
                        return True
                    continue
                if visit(child):
                    return True
        elif isinstance(item, (list, tuple, set)):
            return any(visit(child) for child in item)
        elif isinstance(item, str):
            return _redact_text(
                item,
                keys,
                {_normalize_key(value) for value in resolved.query_parameters},
                resolved.mask,
                resolved.max_text_length,
            ) != item
        return False

    return visit(value)


def _redact(value: Any, keys: set[str], query: set[str], mask: str, limit: int) -> Any:
    if isinstance(value, dict):
        return {
            key: mask if _is_sensitive_key(str(key), keys) else _redact(item, keys, query, mask, limit)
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
    text = _AUTHORIZATION_VALUE_PATTERN.sub(
        lambda match: f"{match.group('prefix')}{mask}",
        text,
    )
    text = _CLI_SECRET_PATTERN.sub(
        lambda match: f"{match.group('prefix')}{mask}",
        text,
    )
    text = _QUOTED_KEY_VALUE_PATTERN.sub(
        lambda match: (
            f"{match.group('prefix')}{match.group('value_quote')}{mask}{match.group('value_quote')}"
            if _is_sensitive_key(match.group("key"), keys)
            else match.group(0)
        ),
        text,
    )
    text = _YAML_KEY_VALUE_PATTERN.sub(
        lambda match: (
            match.group(0)
            if str(match.group("value")).strip("'\"") == mask
            else f"{match.group('prefix')}'{mask}'"
            if _is_sensitive_key(match.group("key"), keys)
            else match.group(0)
        ),
        text,
    )
    text = _UNQUOTED_KEY_VALUE_PATTERN.sub(
        lambda match: (
            f"{match.group('prefix')}{mask}"
            if _is_sensitive_key(match.group("key"), keys | query)
            and match.group("value").strip("'\"") != mask
            else match.group(0)
        ),
        text,
    )
    return text if len(text) <= limit else text[:limit] + f"…<truncated:{len(text) - limit}>"


def _is_sensitive_key(key: str, sensitive: set[str]) -> bool:
    normalized = _normalize_key(key)
    if normalized in sensitive:
        return True
    segments = {part for part in normalized.split("_") if part}
    return bool(
        segments & {"password", "passwd", "secret", "authorization", "token"}
        or "access_token" in normalized
        or "refresh_token" in normalized
        or "api_key" in normalized
    )


def _normalize_key(value: str) -> str:
    """Normalize camelCase, PascalCase, kebab-case, and snake_case keys."""
    text = str(value).strip()
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", text)
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text)
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()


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
        (key, mask if _is_sensitive_key(key, sensitive) else value)
        for key, value in parse_qsl(value, keep_blank_values=True)
    ]
    return urlencode(parameters, safe="*")
