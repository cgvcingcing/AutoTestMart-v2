"""Bound-parameter execution of validated named read and mutation statements."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from time import perf_counter
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from bdd_framework.database.engine_registry import EngineRegistry
from bdd_framework.database.query_catalog import NamedQuery, QueryCatalog
from bdd_framework.database.sql_guard import validate_sql_statement


class DatabaseQueryError(RuntimeError):
    """Raised for a database execution failure without leaking connection details."""


class QueryRowLimitExceeded(DatabaseQueryError):
    """Raised when a named query returns more rows than its configured safety limit."""


class MutationRowLimitExceeded(DatabaseQueryError):
    """Raised when a mutation affects more rows than its declared safety limit."""


@dataclass(frozen=True)
class QueryResult:
    query_id: str
    database: str
    parameters: dict[str, Any]
    rows: list[dict[str, Any]]
    row_count: int
    duration_ms: float


@dataclass(frozen=True)
class MutationResult:
    mutation_id: str
    kind: str
    database: str
    target_table: str
    parameters: dict[str, Any]
    affected_rows: int
    duration_ms: float
    committed: bool


class QueryExecutor:
    def __init__(self, registry: EngineRegistry, catalog: QueryCatalog):
        self.registry = registry
        self.catalog = catalog

    def execute(self, query_id: str, parameters: dict[str, Any] | None = None) -> QueryResult:
        query = self.catalog.get(query_id)
        if query.kind != "select":
            raise DatabaseQueryError(f"数据库命名查询不允许执行变更语句：query_id={query_id}")
        database_config = self.registry.config(query.database)
        permissions = {str(item) for item in database_config.get("permissions", [])}
        if query.kind not in permissions:
            raise DatabaseQueryError(
                f"数据库未授权 {query.kind.upper()}：database={query.database}"
            )
        dialect = str(database_config.get("dialect", "mysql"))
        validate_sql_statement(
            query.sql,
            expected_kind="select",
            dialect=dialect,
            default_database=query.database,
            allowed_access=database_config.get("access", {}),
        )
        bound = query.bind_parameters(parameters)
        max_rows = min(
            int(database_config.get("max_rows", 1000)),
            query.max_rows if query.max_rows is not None else int(database_config.get("max_rows", 1000)),
        )
        return self._execute_query(query, bound, max_rows)

    def execute_mutation(
        self,
        mutation_id: str,
        parameters: dict[str, Any] | None = None,
    ) -> MutationResult:
        query = self.catalog.get(mutation_id)
        if query.kind == "select":
            raise DatabaseQueryError(f"数据库命名变更不能执行 SELECT：mutation_id={mutation_id}")
        database_config = self.registry.config(query.database)
        permissions = {str(item) for item in database_config.get("permissions", [])}
        if query.kind not in permissions:
            raise DatabaseQueryError(
                f"数据库未授权 {query.kind.upper()}：database={query.database}"
            )
        dialect = str(database_config.get("dialect", "mysql"))
        validate_sql_statement(
            query.sql,
            expected_kind=query.kind,
            dialect=dialect,
            target_table=query.target_table,
            default_database=query.database,
            allowed_access=database_config.get("access", {}),
        )
        bound = query.bind_parameters(parameters)
        configured_limit = int(database_config.get("max_affected_rows", 100))
        max_affected_rows = min(
            configured_limit,
            query.max_affected_rows if query.max_affected_rows is not None else configured_limit,
        )
        return self._execute_mutation(query, bound, max_affected_rows)

    def _execute_query(
        self,
        query: NamedQuery,
        parameters: dict[str, Any],
        max_rows: int,
    ) -> QueryResult:
        started = perf_counter()
        try:
            engine = self.registry.get(query.database)
            with engine.connect() as connection:
                cursor = connection.execute(text(query.sql), parameters)
                raw_rows = cursor.mappings().fetchmany(max_rows + 1)
        except SQLAlchemyError:
            raise DatabaseQueryError(
                f"数据库命名查询执行失败：query_id={query.query_id}, database={query.database}"
            ) from None
        duration_ms = round((perf_counter() - started) * 1000, 3)
        if len(raw_rows) > max_rows:
            raise QueryRowLimitExceeded(
                f"数据库命名查询超过最大行数：query_id={query.query_id}, max_rows={max_rows}"
            )
        rows = [
            {str(key): _json_safe(value) for key, value in row.items()}
            for row in raw_rows
        ]
        return QueryResult(
            query_id=query.query_id,
            database=query.database,
            parameters={key: _json_safe(value) for key, value in parameters.items()},
            rows=rows,
            row_count=len(rows),
            duration_ms=duration_ms,
        )

    def _execute_mutation(
        self,
        query: NamedQuery,
        parameters: dict[str, Any],
        max_affected_rows: int,
    ) -> MutationResult:
        started = perf_counter()
        try:
            engine = self.registry.get(query.database, access="write")
            with engine.begin() as connection:
                cursor = connection.execute(text(query.sql), parameters)
                affected_rows = int(cursor.rowcount)
                if affected_rows < 0:
                    raise DatabaseQueryError(
                        f"数据库命名变更无法确定影响行数：mutation_id={query.query_id}"
                    )
                if affected_rows > max_affected_rows:
                    raise MutationRowLimitExceeded(
                        f"数据库命名变更超过最大影响行数：mutation_id={query.query_id}, "
                        f"max_affected_rows={max_affected_rows}, actual={affected_rows}"
                    )
        except (MutationRowLimitExceeded, DatabaseQueryError):
            raise
        except SQLAlchemyError:
            raise DatabaseQueryError(
                f"数据库命名变更执行失败：mutation_id={query.query_id}, database={query.database}"
            ) from None
        duration_ms = round((perf_counter() - started) * 1000, 3)
        return MutationResult(
            mutation_id=query.query_id,
            kind=query.kind,
            database=query.database,
            target_table=str(query.target_table),
            parameters={key: _json_safe(value) for key, value in parameters.items()},
            affected_rows=affected_rows,
            duration_ms=duration_ms,
            committed=True,
        )


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    if isinstance(value, bytes):
        return f"<binary:{len(value)} bytes>"
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    return value
