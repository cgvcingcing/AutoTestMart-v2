"""Assertion helpers for API results."""

from typing import Any

from bdd_framework.extractor import extract_one


def assert_status_code(result: dict[str, Any], expected: int) -> None:
    """Assert normalized response status code."""
    actual = int(result["status_code"])
    assert actual == expected, f"响应状态码不符合预期：expected={expected}, actual={actual}"


def assert_jsonpath_equals(result: dict[str, Any], expression: str, expected: str) -> None:
    """Assert a JSONPath value equals expected string after simple normalization."""
    actual = extract_one(result["response_body"], expression)
    expected_value = _normalize_expected(expected)
    assert actual == expected_value, (
        f"响应字段不符合预期：jsonpath={expression}, expected={expected_value}, actual={actual}"
    )


def _normalize_expected(value: str) -> Any:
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

