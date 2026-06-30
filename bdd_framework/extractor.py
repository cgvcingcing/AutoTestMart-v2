"""JSONPath extraction helpers."""

from typing import Any

from jsonpath_ng import parse


def extract_one(data: Any, expression: str) -> Any:
    """Extract one value by JSONPath expression."""
    matches = [match.value for match in parse(expression).find(data)]
    if not matches:
        raise AssertionError(f"JSONPath 未提取到值：{expression}")
    if len(matches) == 1:
        return matches[0]
    return matches


def extract_first_non_empty(data: Any, expression: str, empty_message: str) -> Any:
    """Extract the first non-empty scalar value by JSONPath expression."""
    matches = [match.value for match in parse(expression).find(data)]
    for value in _flatten(matches):
        if value not in (None, ""):
            return value
    raise AssertionError(empty_message)


def _flatten(values: list[Any]) -> list[Any]:
    flattened: list[Any] = []
    for value in values:
        if isinstance(value, list):
            flattened.extend(_flatten(value))
        else:
            flattened.append(value)
    return flattened
