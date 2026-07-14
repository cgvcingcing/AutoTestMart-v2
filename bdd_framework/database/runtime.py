"""Composition root for controlled database reads and mutations."""

from __future__ import annotations

from typing import Any

from bdd_framework.database.assertions import poll_until_assertion
from bdd_framework.database.engine_registry import EngineRegistry
from bdd_framework.database.executor import MutationResult, QueryExecutor, QueryResult
from bdd_framework.database.query_catalog import QueryCatalog
from bdd_framework.workspace_config import WorkspaceConfig, load_workspace_config


class DatabaseRuntime:
    def __init__(self, workspace: WorkspaceConfig):
        self.workspace = workspace
        self.registry = EngineRegistry(workspace.databases())
        self.catalog = QueryCatalog.load(workspace.database_query_paths(), workspace.input_root)
        configured = set(workspace.databases())
        for query_id in self.catalog.query_ids:
            statement = self.catalog.get(query_id)
            database = statement.database
            if database not in configured:
                raise ValueError(f"命名查询 {query_id} 引用了未配置数据库：{database}")
            if statement.kind != "select":
                config = workspace.databases()[database]
                if not bool(config.get("write_enabled", False)):
                    raise ValueError(f"命名变更 {query_id} 引用了未启用写能力的数据库：{database}")
                allowed = {str(item).lower() for item in config.get("allowed_write_tables", [])}
                if str(statement.target_table).lower() not in allowed:
                    raise ValueError(
                        f"命名变更 {query_id} 的目标表不在数据库白名单：{statement.target_table}"
                    )
        self.executor = QueryExecutor(self.registry, self.catalog)

    @classmethod
    def from_active_workspace(cls) -> "DatabaseRuntime":
        return cls(load_workspace_config())

    def execute(self, query_id: str, parameters: dict[str, Any] | None = None) -> QueryResult:
        return self.executor.execute(query_id, parameters)

    def execute_mutation(
        self,
        mutation_id: str,
        parameters: dict[str, Any] | None = None,
    ) -> MutationResult:
        return self.executor.execute_mutation(mutation_id, parameters)

    def poll(
        self,
        query_id: str,
        parameters: dict[str, Any] | None,
        assertion: dict[str, Any],
        timeout_seconds: float,
        interval_seconds: float,
    ) -> tuple[QueryResult, int]:
        return poll_until_assertion(
            self.executor,
            query_id,
            parameters,
            assertion,
            timeout_seconds,
            interval_seconds,
        )

    def evidence_max_rows(self, database: str) -> int:
        return int(self.registry.config(database).get("evidence_max_rows", 20))

    def close(self) -> None:
        self.registry.dispose()
