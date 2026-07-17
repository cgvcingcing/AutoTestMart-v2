"""Template rendering helpers."""

from datetime import datetime, timezone
import re
from typing import Any

from jinja2 import StrictUndefined, Undefined
from jinja2.exceptions import UndefinedError
from jinja2.nativetypes import NativeEnvironment

_PURE_VARIABLE_PATTERN = re.compile(r"^\s*\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}\s*$")
_JINJA_ENV = NativeEnvironment(undefined=StrictUndefined, autoescape=False)
_JINJA_ENV.filters["utc_iso8601"] = lambda value: (
    datetime.fromtimestamp(int(value), tz=timezone.utc).isoformat().replace("+00:00", "Z")
)


def render_value(value: Any, variables: dict[str, Any]) -> Any:
    """Render strings recursively with Jinja2 variables."""
    if isinstance(value, str):
        # Dataset values may intentionally be numeric-looking strings (for
        # example product codes). Only template expressions should be rendered
        # and scalar-coerced; untouched YAML strings must preserve their type.
        if "{{" not in value and "{%" not in value and "{#" not in value:
            return value
        pure_variable = _PURE_VARIABLE_PATTERN.match(value)
        if pure_variable:
            variable_name = pure_variable.group(1)
            if variable_name in variables:
                return variables[variable_name]
        rendered = _JINJA_ENV.from_string(value).render(**variables)
        if isinstance(rendered, Undefined):
            raise UndefinedError(str(rendered._undefined_name))
        return rendered
    if isinstance(value, dict):
        return {key: render_value(item, variables) for key, item in value.items()}
    if isinstance(value, list):
        return [render_value(item, variables) for item in value]
    return value
