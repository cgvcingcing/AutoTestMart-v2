"""Configuration-driven evidence and material redaction."""

from __future__ import annotations

import json
import re
from copy import deepcopy
from hashlib import sha256
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bdd_framework.config.models import DEFAULT_SENSITIVE_KEYS, RedactionConfig

_URL_PATTERN = re.compile(
    r"(?:https?|mysql|postgres(?:ql)?|redis|mongodb|amqp)s?://[^\s<>'\"]+",
    re.IGNORECASE,
)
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
    r"(?P<value>(?:(?:Bearer|Basic|Token|Digest)\s+)?[^\s,;\]\[{}'\"?&#]+)",
    re.IGNORECASE,
)
_AUTHORIZATION_VALUE_PATTERN = re.compile(
    r"(?i)(?P<prefix>\b(?:authorization|proxy-authorization)\s*[:=]\s*)"
    r"(?P<value>(?:(?:bearer|basic|token|digest)\s+)?[^\s,;'\"]+)"
)
_STANDALONE_AUTH_SCHEME_PATTERN = re.compile(
    r"(?i)(?P<prefix>\b(?:bearer|basic)\s+)(?P<value>[A-Za-z0-9._~+/=-]{12,})"
)
_CLI_SECRET_PATTERN = re.compile(
    r"(?i)(?P<prefix>--(?:password|passwd|token|secret|api-key)\s+)(?P<value>[^\s]+)"
)
_CJK_PATTERN = re.compile(r"[\u4e00-\u9fff]")
_LONG_ASCII_SECRET_PATTERN = re.compile(r"[A-Za-z0-9_+/=-]{12,}")
_SENSITIVE_SEGMENTS = {
    "password",
    "passwd",
    "pwd",
    "secret",
    "authorization",
    "token",
    "cookie",
    "jwt",
    "credential",
    "credentials",
    "ticket",
    "signature",
    "passport",
}
_SENSITIVE_SUBSTRINGS = (
    "access_token",
    "refresh_token",
    "api_key",
    "apikey",
    "access_key",
    "secret_key",
    "private_key",
    "app_key",
    "app_secret",
    "session_id",
    "sessionid",
    "session_key",
    "jsessionid",
    "auth_code",
)
REDACTED = "***REDACTED***"
_NON_CREDENTIAL_KEY_CONTAINERS = frozenset({"target_origins", "table_counts", "row_counts"})
_DEFAULT_NORMALIZED_KEYS: frozenset[str] = frozenset()


def _config(config: RedactionConfig | None = None) -> RedactionConfig:
    return config or RedactionConfig()


def redact_data(
    value: Any,
    extra_sensitive_keys: set[str] | None = None,
    *,
    config: RedactionConfig | None = None,
) -> Any:
    resolved = _config(config)
    keys = {_normalize_key(item) for item in resolved.keys} | {
        _normalize_key(item) for item in (extra_sensitive_keys or set())
    }
    query = {_normalize_key(item) for item in resolved.query_parameters}
    return _redact(deepcopy(value), keys, query, resolved.mask, resolved.max_text_length)


def redact_response_body(
    value: Any,
    *,
    config: RedactionConfig | None = None,
) -> Any:
    """Apply response-evidence retention, binary, size, and redaction policy."""
    resolved = _config(config)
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
) -> bool:
    """Return whether structured persisted evidence still contains a sensitive value."""
    resolved = _config(config)
    keys = {_normalize_key(item) for item in resolved.keys}
    query = {_normalize_key(item) for item in resolved.query_parameters}

    def visit(item: Any, *, key_as_service_alias: bool = False) -> bool:
        if isinstance(item, dict):
            for key, child in item.items():
                key_text = str(key)
                if key_text in _NON_CREDENTIAL_KEY_CONTAINERS and isinstance(child, dict):
                    if visit(child, key_as_service_alias=True):
                        return True
                    continue
                if not key_as_service_alias and is_sensitive_key(key_text, keys):
                    if child not in (None, "", resolved.mask):
                        return True
                    continue
                if visit(child):
                    return True
        elif isinstance(item, (list, tuple, set)):
            return any(visit(child) for child in item)
        elif isinstance(item, str):
            return _redact_text(item, keys, query, resolved.mask, resolved.max_text_length) != item
        return False

    return visit(value)


def is_sensitive_key(key: str, sensitive: set[str] | frozenset[str] | None = None) -> bool:
    """Check whether a field/header/parameter name is sensitive without matching unrelated words."""
    active = _DEFAULT_NORMALIZED_KEYS if sensitive is None else sensitive
    normalized = _normalize_key(key)
    if not normalized:
        return False
    if normalized in active:
        return True
    if normalized.endswith("_sign") or normalized.endswith("_auth"):
        return True
    segments = {part for part in normalized.split("_") if part}
    if segments & _SENSITIVE_SEGMENTS:
        return True
    return any(part in normalized for part in _SENSITIVE_SUBSTRINGS)


def _normalize_key(value: str) -> str:
    """Normalize camelCase, PascalCase, kebab-case, and snake_case keys."""
    text = str(value).strip()
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", text)
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text)
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()


_DEFAULT_NORMALIZED_KEYS = frozenset(_normalize_key(item) for item in DEFAULT_SENSITIVE_KEYS)


def _is_prose_description(value: str) -> bool:
    """Preserve natural-language Chinese requirement rules like '- password: 长度 8-20 位'."""
    stripped = value.strip()
    if not stripped or "=" in stripped:
        return False
    if re.match(r"(?i)^(?:bearer|basic|token|digest)\s+", stripped):
        return False
    if len(_CJK_PATTERN.findall(stripped)) < 2:
        return False
    if _LONG_ASCII_SECRET_PATTERN.search(stripped):
        return False
    return True


def _redact(
    value: Any,
    keys: set[str],
    query: set[str],
    mask: str,
    limit: int,
    *,
    key_as_service_alias: bool = False,
) -> Any:
    if isinstance(value, dict):
        result: dict[Any, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if key_text in _NON_CREDENTIAL_KEY_CONTAINERS and isinstance(item, dict):
                result[key] = _redact(item, keys, query, mask, limit, key_as_service_alias=True)
            elif not key_as_service_alias and is_sensitive_key(key_text, keys):
                result[key] = mask
            else:
                result[key] = _redact(item, keys, query, mask, limit)
        return result
    if isinstance(value, (list, tuple, set)):
        return [_redact(item, keys, query, mask, limit) for item in value]
    if isinstance(value, bytes):
        return f"<binary:{len(value)} bytes>"
    if isinstance(value, BaseException):
        return _redact_text(str(value), keys, query, mask, limit)
    if isinstance(value, str):
        return _redact_text(value, keys, query, mask, limit)
    return value


def _redact_unquoted(text: str, sensitive: set[str], mask: str) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group("key")
        value = match.group("value")
        if is_sensitive_key(key, sensitive):
            if value.strip("'\"") == mask or _is_prose_description(value):
                return match.group(0)
            return f"{match.group('prefix')}{mask}"
        if "=" in value or ":" in value:
            return f"{match.group('prefix')}{_redact_unquoted(value, sensitive, mask)}"
        return match.group(0)

    return _UNQUOTED_KEY_VALUE_PATTERN.sub(replace, text)


def _redact_text(text: str, keys: set[str], query: set[str], mask: str, limit: int) -> str:
    text = _URL_PATTERN.sub(lambda match: _redact_url(match.group(0), keys | query, mask), text)
    text = _AUTHORIZATION_VALUE_PATTERN.sub(
        lambda match: (
            match.group(0)
            if _is_prose_description(match.group("value"))
            else f"{match.group('prefix')}{mask}"
        ),
        text,
    )
    text = _STANDALONE_AUTH_SCHEME_PATTERN.sub(
        lambda match: (
            match.group(0)
            if match.group("value") == mask
            else f"{match.group('prefix')}{mask}"
        ),
        text,
    )
    text = _CLI_SECRET_PATTERN.sub(
        lambda match: f"{match.group('prefix')}{mask}",
        text,
    )
    text = _QUOTED_KEY_VALUE_PATTERN.sub(
        lambda match: (
            f"{match.group('prefix')}{match.group('value_quote')}{mask}{match.group('value_quote')}"
            if is_sensitive_key(match.group("key"), keys)
            and not _is_prose_description(match.group("value"))
            else match.group(0)
        ),
        text,
    )
    text = _YAML_KEY_VALUE_PATTERN.sub(
        lambda match: (
            match.group(0)
            if str(match.group("value")).strip("'\"") == mask
            or _is_prose_description(match.group("value"))
            else f"{match.group('prefix')}'{mask}'"
            if is_sensitive_key(match.group("key"), keys)
            else match.group(0)
        ),
        text,
    )
    text = _redact_unquoted(text, keys | query, mask)
    return text if len(text) <= limit else text[:limit] + f"…<truncated:{len(text) - limit}>"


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
    path = _redact_path(parts.path, sensitive, mask)
    query = _redact_parameters(parts.query, sensitive, mask)
    fragment = (
        _redact_parameters(parts.fragment, sensitive, mask)
        if "=" in parts.fragment
        else parts.fragment
    )
    return urlunsplit((parts.scheme, netloc, path, query, fragment)) + trailing


def _redact_path(path: str, sensitive: set[str], mask: str) -> str:
    if ";" not in path:
        return path
    segments = []
    for segment in path.split("/"):
        if ";" not in segment:
            segments.append(segment)
            continue
        head, *params = segment.split(";")
        cleaned = [head]
        for param in params:
            if "=" in param:
                key, value = param.split("=", 1)
                cleaned.append(f"{key}={mask if is_sensitive_key(key, sensitive) else value}")
            else:
                cleaned.append(param)
        segments.append(";".join(cleaned))
    return "/".join(segments)


def _redact_parameters(value: str, sensitive: set[str], mask: str) -> str:
    parameters = [
        (key, mask if is_sensitive_key(key, sensitive) else value)
        for key, value in parse_qsl(value, keep_blank_values=True)
    ]
    return urlencode(parameters, safe="*")
