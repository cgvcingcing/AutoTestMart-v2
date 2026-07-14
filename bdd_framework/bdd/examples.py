"""Expand Gherkin example placeholders in executable binding assets."""

from __future__ import annotations

import json
import re
from typing import Any


def find_placeholders(value: Any) -> set[str]:
    """Return placeholder names found anywhere in a JSON-compatible value."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return set(re.findall(r"<([A-Za-z0-9_\u4e00-\u9fff.-]+)>", text))


def render_example(value: Any, row: dict[str, Any]) -> Any:
    """Recursively replace ``<column>`` placeholders with one Examples row."""
    if isinstance(value, str):
        rendered = value
        for key, replacement in row.items():
            rendered = rendered.replace(f"<{key}>", str(replacement))
        return rendered
    if isinstance(value, list):
        return [render_example(item, row) for item in value]
    if isinstance(value, dict):
        return {key: render_example(item, row) for key, item in value.items()}
    return value


def expand_for_examples(value: dict[str, Any], examples: list[dict[str, Any]]) -> list[tuple[dict[str, Any], int | None]]:
    """Expand a binding object once per Examples row when it contains placeholders."""
    if not find_placeholders(value) or not examples:
        return [(value, None)]
    return [(render_example(value, row), index) for index, row in enumerate(examples)]
