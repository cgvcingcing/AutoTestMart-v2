"""AST-based safety policy for named read and mutation SQL statements."""

from __future__ import annotations

from typing import Literal

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError


StatementKind = Literal["select", "insert", "update", "delete"]


class SqlSafetyError(ValueError):
    """Raised when SQL violates the framework's named-statement policy."""


_ALWAYS_BANNED_NODE_NAMES = (
    "Alter",
    "Analyze",
    "Call",
    "Command",
    "Copy",
    "Create",
    "Drop",
    "Execute",
    "Grant",
    "LoadData",
    "Lock",
    "Merge",
    "Pragma",
    "Replace",
    "Revoke",
    "Set",
    "TruncateTable",
    "Use",
)


def validate_sql_statement(
    sql: str,
    *,
    expected_kind: StatementKind,
    dialect: str = "mysql",
    target_table: str | None = None,
    allowed_tables: list[str] | tuple[str, ...] | set[str] | None = None,
) -> exp.Expression:
    """Validate one named SQL statement against its declared kind and table boundary."""
    if not isinstance(sql, str) or not sql.strip():
        raise SqlSafetyError("SQL 不得为空")
    try:
        statements = [item for item in sqlglot.parse(sql, read=dialect) if item is not None]
    except ParseError as exc:
        raise SqlSafetyError("SQL 无法被安全解析") from exc
    if len(statements) != 1:
        raise SqlSafetyError("只允许一条 SQL 语句，禁止多语句执行")

    statement = statements[0]
    actual_kind = _statement_kind(statement)
    if actual_kind != expected_kind:
        raise SqlSafetyError(
            f"SQL 类型与声明不一致：声明={expected_kind}，实际={actual_kind or statement.key.lower()}"
        )
    for node_name in _ALWAYS_BANNED_NODE_NAMES:
        node_type = getattr(exp, node_name, None)
        if node_type is not None and statement.find(node_type) is not None:
            raise SqlSafetyError(f"SQL 包含禁止的 {node_name} 语义")

    into_type = getattr(exp, "Into", None)
    if into_type is not None and statement.find(into_type) is not None:
        raise SqlSafetyError("禁止 SELECT INTO/OUTFILE/DUMPFILE")
    if expected_kind == "select":
        _reject_query_locks(statement)
        return statement

    if expected_kind in {"update", "delete"} and statement.args.get("where") is None:
        raise SqlSafetyError(f"{expected_kind.upper()} 必须包含 WHERE 条件")
    actual_table = _mutation_target(statement)
    if not target_table:
        raise SqlSafetyError("数据库变更必须声明 target_table")
    if _normalize_table(actual_table) != _normalize_table(target_table):
        raise SqlSafetyError(
            f"SQL 目标表与声明不一致：声明={target_table}，实际={actual_table}"
        )
    allowed = {_normalize_table(item) for item in (allowed_tables or [])}
    if _normalize_table(actual_table) not in allowed:
        raise SqlSafetyError(f"数据库变更目标表不在白名单：{actual_table}")
    return statement


def validate_read_only_sql(sql: str, dialect: str = "mysql") -> exp.Expression:
    """Validate a single SELECT/CTE/UNION statement."""
    return validate_sql_statement(sql, expected_kind="select", dialect=dialect)


def _statement_kind(statement: exp.Expression) -> StatementKind | None:
    if isinstance(statement, exp.Insert):
        return "insert"
    if isinstance(statement, exp.Update):
        return "update"
    if isinstance(statement, exp.Delete):
        return "delete"
    if isinstance(statement, exp.Query):
        return "select"
    return None


def _mutation_target(statement: exp.Expression) -> str:
    target = statement.this
    if isinstance(target, exp.Schema):
        target = target.this
    if not isinstance(target, exp.Table):
        raise SqlSafetyError("无法确定数据库变更的唯一目标表")
    parts = [part for part in (target.catalog, target.db, target.name) if part]
    if not parts:
        raise SqlSafetyError("数据库变更目标表不得为空")
    return ".".join(parts)


def _normalize_table(value: str) -> str:
    return ".".join(part.strip("`\"").lower() for part in str(value).split(".") if part)


def _reject_query_locks(statement: exp.Expression) -> None:
    locks = statement.args.get("locks") or []
    if locks:
        raise SqlSafetyError("只读查询禁止 FOR UPDATE/共享锁")
    lock_type = getattr(exp, "Lock", None)
    if lock_type is not None and statement.find(lock_type) is not None:
        raise SqlSafetyError("只读查询禁止锁语义")
