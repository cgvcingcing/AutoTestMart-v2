"""Template rendering helpers."""

import re
from typing import Any

from jinja2 import Environment, StrictUndefined

_PURE_VARIABLE_PATTERN = re.compile(r"^\s*\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}\s*$")
_JINJA_ENV = Environment(undefined=StrictUndefined, autoescape=False)


def render_value(value: Any, variables: dict[str, Any]) -> Any:
    """Render strings recursively with Jinja2 variables."""
    if isinstance(value, str):
        pure_variable = _PURE_VARIABLE_PATTERN.match(value)
        if pure_variable:
            variable_name = pure_variable.group(1)
            if variable_name in variables:
                return variables[variable_name]
        rendered = _JINJA_ENV.from_string(value).render(**variables)
        return _coerce_scalar(rendered)
    if isinstance(value, dict):
        return {key: render_value(item, variables) for key, item in value.items()}
    if isinstance(value, list):
        return [render_value(item, variables) for item in value]
    return value


def _coerce_scalar(value: str) -> Any:
    """Convert simple rendered strings to booleans or ints when safe."""
    lowered = value.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if lowered == "none" or lowered == "null":
        return None
    if value.isdigit():
        return int(value)
    return value
