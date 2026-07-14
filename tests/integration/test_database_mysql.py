from __future__ import annotations

import os
from pathlib import Path

import pytest


def test_mysql_executor_closes_named_insert_update_delete_loop(monkeypatch):
    if os.environ.get("AUTOTESTMART_RUN_MYSQL_INTEGRATION") != "1":
        pytest.skip("set AUTOTESTMART_RUN_MYSQL_INTEGRATION=1 to enable")

    pytest.importorskip("testcontainers.mysql")
    docker = pytest.importorskip("docker")
    try:
        client = docker.from_env()
        client.ping()
    except Exception as exc:
        pytest.skip(f"Docker is unavailable: {exc}")
    finally:
        if "client" in locals():
            client.close()

    from testcontainers.mysql import MySqlContainer

    from bdd_framework.database.engine_registry import EngineRegistry
    from sqlalchemy import text

    from bdd_framework.database.executor import QueryExecutor
    from bdd_framework.database.query_catalog import NamedQuery, QueryCatalog, QueryParameter

    with MySqlContainer("mysql:8.0") as mysql:
        monkeypatch.setenv("AUTOTESTMART_TEST_MYSQL_URL", mysql.get_connection_url())
        monkeypatch.setenv("AUTOTESTMART_TEST_MYSQL_WRITE_URL", mysql.get_connection_url())
        monkeypatch.setenv("AUTOTESTMART_ENV", "test")
        registry = EngineRegistry({
            "test_mysql": {
                "dialect": "mysql",
                "url_env": "AUTOTESTMART_TEST_MYSQL_URL",
                "write_enabled": True,
                "write_url_env": "AUTOTESTMART_TEST_MYSQL_WRITE_URL",
                "allowed_write_tables": ["activity"],
                "max_affected_rows": 2,
                "write_guard_env": "AUTOTESTMART_ENV",
                "write_guard_allowed_values": ["test"],
                "max_rows": 10,
            }
        })
        statements = {
            "integration.bound_value": NamedQuery(
                query_id="integration.bound_value",
                database="test_mysql",
                sql_path=Path("<integration-test>"),
                sql="SELECT :value AS value",
                parameters={"value": QueryParameter(type="integer")},
                max_rows=1,
            ),
            "integration.insert": NamedQuery(
                query_id="integration.insert", database="test_mysql", sql_path=Path("<integration-test>"),
                sql="INSERT INTO activity(id, status) VALUES (:id, :status)",
                parameters={"id": QueryParameter(type="integer"), "status": QueryParameter(type="string")},
                kind="insert", target_table="activity", max_affected_rows=1,
            ),
            "integration.update": NamedQuery(
                query_id="integration.update", database="test_mysql", sql_path=Path("<integration-test>"),
                sql="UPDATE activity SET status=:status WHERE id=:id",
                parameters={"id": QueryParameter(type="integer"), "status": QueryParameter(type="string")},
                kind="update", target_table="activity", max_affected_rows=1,
            ),
            "integration.delete": NamedQuery(
                query_id="integration.delete", database="test_mysql", sql_path=Path("<integration-test>"),
                sql="DELETE FROM activity WHERE id=:id",
                parameters={"id": QueryParameter(type="integer")},
                kind="delete", target_table="activity", max_affected_rows=1,
            ),
        }
        catalog = QueryCatalog(statements)
        try:
            with registry.get("test_mysql", access="write").begin() as connection:
                connection.execute(text("CREATE TABLE activity (id BIGINT PRIMARY KEY, status VARCHAR(32))"))
            executor = QueryExecutor(registry, catalog)
            inserted = executor.execute_mutation("integration.insert", {"id": 42, "status": "NEW"})
            updated = executor.execute_mutation("integration.update", {"id": 42, "status": "READY"})
            result = executor.execute(
                "integration.bound_value",
                {"value": 42},
            )
            deleted = executor.execute_mutation("integration.delete", {"id": 42})
        finally:
            registry.dispose()

    assert (inserted.affected_rows, updated.affected_rows, deleted.affected_rows) == (1, 1, 1)
    assert result.row_count == 1
    assert result.rows == [{"value": 42}]
