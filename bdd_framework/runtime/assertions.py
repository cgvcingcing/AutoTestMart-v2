"""Shared explicit assertion helpers for API and database results."""

from operator import eq, ge, gt, le, lt, ne
import json
from typing import Any, Callable

from bdd_framework.runtime.extraction import extract_one


COMPARISON_OPERATORS: dict[str, Callable[[Any, Any], bool]] = {
    "==": eq,
    "!=": ne,
    ">": gt,
    ">=": ge,
    "<": lt,
    "<=": le,
}


def assert_comparison(actual: Any, expected: Any, operator: str, message: str) -> None:
    """Raise an explicit assertion failure for a supported comparison."""
    comparator = COMPARISON_OPERATORS.get(operator)
    if comparator is None:
        raise AssertionError(f"不支持的比较符：{operator}")
    if not comparator(actual, expected):
        raise AssertionError(message)


def assert_status_code(result: dict[str, Any], expected: int) -> None:
    """Assert normalized response status code."""
    actual = int(result["status_code"])
    assert_comparison(
        actual,
        expected,
        "==",
        f"响应状态码不符合预期：expected={expected}, actual={actual}",
    )


def assert_jsonpath_equals(result: dict[str, Any], expression: str, expected: str) -> None:
    """Assert a JSONPath value equals expected string after simple normalization."""
    actual = extract_one(result["response_body"], expression)
    expected_value = normalize_expected(expected)
    assert_comparison(
        actual,
        expected_value,
        "==",
        f"响应字段不符合预期：jsonpath={expression}, expected={expected_value}, actual={actual}",
    )


def normalize_expected(value: str) -> Any:
    """Parse an explicit JSON scalar while preserving ordinary strings."""
    candidate = value.strip()
    lowered = candidate.lower()
    if lowered in {"true", "false", "null"}:
        candidate = lowered
    try:
        parsed = json.loads(candidate)
    except (json.JSONDecodeError, TypeError):
        return value
    return parsed if not isinstance(parsed, (dict, list)) else value
