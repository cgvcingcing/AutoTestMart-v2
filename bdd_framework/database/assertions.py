"""Assertions and eventual-consistency polling for query results."""

from __future__ import annotations

from typing import Any, Callable

from tenacity import Retrying, retry_if_exception_type, stop_after_delay, wait_fixed

from bdd_framework.database.executor import MutationResult, QueryExecutor, QueryResult
from bdd_framework.extractor import extract_one


_OPERATORS: dict[str, Callable[[Any, Any], bool]] = {
    "==": lambda actual, expected: actual == expected,
    "!=": lambda actual, expected: actual != expected,
    ">": lambda actual, expected: actual > expected,
    ">=": lambda actual, expected: actual >= expected,
    "<": lambda actual, expected: actual < expected,
    "<=": lambda actual, expected: actual <= expected,
}


class DatabasePollingAssertionError(AssertionError):
    def __init__(self, message: str, result: QueryResult, attempts: int):
        super().__init__(message)
        self.result = result
        self.attempts = attempts


def assert_query_result(result: QueryResult, assertion: dict[str, Any]) -> None:
    assertion_type = assertion.get("type")
    if assertion_type == "row_count":
        operator = str(assertion.get("operator", "=="))
        if operator not in _OPERATORS:
            raise AssertionError(f"不支持的数据库行数比较符：{operator}")
        expected = int(assertion.get("expected"))
        actual = result.row_count
        assert _OPERATORS[operator](actual, expected), (
            f"数据库查询行数不符合预期：query_id={result.query_id}, "
            f"expected {operator} {expected}, actual={actual}"
        )
        return
    if assertion_type == "jsonpath_equals":
        expression = str(assertion.get("jsonpath", ""))
        if not expression:
            raise AssertionError("数据库 JSONPath 断言缺少 jsonpath")
        actual = extract_one(result.rows, expression)
        expected = assertion.get("expected")
        assert actual == expected, (
            f"数据库查询字段不符合预期：query_id={result.query_id}, "
            f"jsonpath={expression}, expected={expected}, actual={actual}"
        )
        return
    raise AssertionError(f"不支持的数据库断言类型：{assertion_type}")


def extract_query_value(result: QueryResult, expression: str) -> Any:
    return extract_one(result.rows, expression)


def assert_mutation_result(result: MutationResult, assertion: dict[str, Any]) -> None:
    """Assert the affected-row contract of a committed named mutation."""
    operator = str(assertion.get("operator", "=="))
    if operator not in _OPERATORS:
        raise AssertionError(f"不支持的数据库影响行数比较符：{operator}")
    expected = int(assertion.get("expected"))
    actual = result.affected_rows
    assert _OPERATORS[operator](actual, expected), (
        f"数据库变更影响行数不符合预期：mutation_id={result.mutation_id}, "
        f"expected {operator} {expected}, actual={actual}"
    )


def poll_until_assertion(
    executor: QueryExecutor,
    query_id: str,
    parameters: dict[str, Any] | None,
    assertion: dict[str, Any],
    timeout_seconds: float,
    interval_seconds: float,
) -> tuple[QueryResult, int]:
    attempts = 0
    result: QueryResult | None = None
    retrying = Retrying(
        stop=stop_after_delay(timeout_seconds),
        wait=wait_fixed(interval_seconds),
        retry=retry_if_exception_type(AssertionError),
        reraise=True,
    )
    try:
        for attempt in retrying:
            with attempt:
                attempts += 1
                result = executor.execute(query_id, parameters)
                assert_query_result(result, assertion)
    except AssertionError as exc:
        if result is not None:
            raise DatabasePollingAssertionError(str(exc), result, attempts) from exc
        raise
    if result is None:
        raise AssertionError(f"数据库轮询未执行：query_id={query_id}")
    return result, attempts
