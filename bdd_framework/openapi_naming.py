"""Naming helpers for OpenAPI generated artifacts."""

from __future__ import annotations

import hashlib
import re

from bdd_framework.openapi_index import OpenApiOperation


TECHNICAL_PREFIXES = {"api", "svc"}
VERB_WORDS = {
    "check",
    "count",
    "delete",
    "detect",
    "filter",
    "find",
    "generate",
    "get",
    "is",
    "list",
    "load",
    "page",
    "remove",
    "search",
    "simple",
    "sync",
    "syn",
    "update",
}


def build_operation_key_map(operations: list[OpenApiOperation]) -> dict[tuple[str, str, str, str], str]:
    """Return stable short keys for operations, adding a hash only on conflict."""
    base_keys = {operation_identity(operation): operation_key(operation) for operation in operations}
    counts: dict[str, int] = {}
    for key in base_keys.values():
        counts[key] = counts.get(key, 0) + 1

    result: dict[tuple[str, str, str, str], str] = {}
    for identity, key in base_keys.items():
        if counts[key] == 1:
            result[identity] = key
            continue
        digest = hashlib.sha1("|".join(identity).encode("utf-8")).hexdigest()[:6]
        result[identity] = f"{key}_{digest}"
    return result


def operation_identity(operation: OpenApiOperation) -> tuple[str, str, str, str]:
    """Return the stable identity used by operation key maps."""
    return (operation.source_id, operation.operation_id, operation.method, operation.path)


def operation_key(operation: OpenApiOperation) -> str:
    """Create a readable short key from an OpenAPI path."""
    key = path_key(operation.path)
    if key:
        return key
    return to_snake_identifier(operation.operation_id)


def path_key(path: str) -> str:
    """Create a snake_case key from an API path."""
    segment_words = [_segment_words(segment) for segment in path.split("/") if segment]
    segment_words = [words for words in segment_words if words]
    while segment_words and "_".join(segment_words[0]) in TECHNICAL_PREFIXES:
        segment_words.pop(0)
    if not segment_words:
        return ""

    resource_variants = _resource_variants(segment_words[0])
    normalized_segments = [segment_words[0]]
    for words in segment_words[1:]:
        normalized_segments.append(_trim_repeated_resource(words, resource_variants))

    words = [word for segment in normalized_segments for word in segment]
    return "_".join(words)


def field_key(name: str) -> str:
    """Create a readable short key for parameter or field names."""
    return to_snake_identifier(name)


def to_snake_identifier(value: str) -> str:
    """Normalize a mixed-case string into a lowercase snake identifier."""
    words = _words(value)
    return "_".join(words) or "generated"


def _segment_words(segment: str) -> list[str]:
    return _words(segment.strip("{}"))


def _words(value: str) -> list[str]:
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    value = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", value)
    words = [part.lower() for part in re.split(r"[^A-Za-z0-9]+", value) if part]
    return _merge_known_word_splits(words)


def _merge_known_word_splits(words: list[str]) -> list[str]:
    merged: list[str] = []
    index = 0
    while index < len(words):
        if words[index : index + 2] == ["tran", "sport"]:
            merged.append("transport")
            index += 2
            continue
        merged.append(words[index])
        index += 1
    return merged


def _resource_variants(words: list[str]) -> set[str]:
    variants = set(words)
    for word in words:
        if word.endswith("ies") and len(word) > 3:
            variants.add(f"{word[:-3]}y")
        elif word.endswith("s") and len(word) > 1:
            variants.add(word[:-1])
        else:
            variants.add(f"{word}s")
    return variants


def _trim_repeated_resource(words: list[str], resource_variants: set[str]) -> list[str]:
    if len(words) > 2 and words[0] in VERB_WORDS:
        trimmed = [words[0], *[word for word in words[1:] if word not in resource_variants]]
        return trimmed if len(trimmed) > 1 else words
    return words
