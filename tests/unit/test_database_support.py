from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from bdd_framework.config.models import RedactionConfig, WorkspaceConfigModel
from bdd_framework.runtime.data_sources import _load_source
from bdd_framework.database.assertions import assert_mutation_result, assert_query_result, poll_until_assertion
from bdd_framework.database.evidence import build_mutation_evidence, build_query_evidence
from bdd_framework.database.engine_registry import DatabaseConfigurationError, EngineRegistry
from bdd_framework.database.executor import (
    DatabaseQueryError,
    MutationResult,
    MutationRowLimitExceeded,
    QueryExecutor,
    QueryResult,
    QueryRowLimitExceeded,
)
from bdd_framework.database.query_catalog import NamedQuery, QueryCatalog, QueryCatalogError, QueryParameter
from bdd_framework.database.sql_guard import SqlSafetyError, validate_read_only_sql, validate_sql_statement
from bdd_framework.domain import BoundOperation
from bdd_framework.bdd.compiler import _compile_database_assertion, _compile_database_mutation


class _StaticRegistry:
    def __init__(self, engine, max_rows=1000, max_affected_rows=100, allow_mutations=True):
        self.engine = engine
        self.max_rows = max_rows
        self.max_affected_rows = max_affected_rows
        self.allow_mutations = allow_mutations

    def config(self, database):
        assert database == "test"
        permissions = ["select"]
        if self.allow_mutations:
            permissions.extend(["insert", "update", "delete"])
        return {
            "dialect": "sqlite",
            "max_rows": self.max_rows,
            "evidence_max_rows": 1,
            "permissions": permissions,
            "access": {"test": {"tables": ["activity"], "permissions": permissions}},
            "max_affected_rows": self.max_affected_rows,
        }

    def get(self, database, access="read"):
        assert database == "test"
        assert access in {"read", "write"}
        return self.engine


def _executor(sql: str, *, max_rows=1000, query_max_rows=None, parameters=None):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    query = NamedQuery(
        query_id="test.query",
        database="test",
        sql_path=Path("query.sql"),
        sql=sql,
        parameters=parameters or {},
        max_rows=query_max_rows,
    )
    return QueryExecutor(_StaticRegistry(engine, max_rows=max_rows), QueryCatalog({query.query_id: query}))


TEST_DATABASE_ACCESS = {
    "test": {
        "tables": ["activity"],
        "permissions": ["select", "insert", "update", "delete"],
    }
}


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO activity(id) VALUES (1)",
        "UPDATE activity SET status = 'RUNNING'",
        "DELETE FROM activity",
        "DROP TABLE activity",
        "CALL publish_activity()",
        "SELECT * FROM activity FOR UPDATE",
        "SELECT * FROM activity LOCK IN SHARE MODE",
        "SELECT 1; SELECT 2",
        "SELECT * FROM activity INTO OUTFILE '/tmp/activity.csv'",
    ],
)
def test_readonly_guard_rejects_write_lock_file_and_multi_statement_sql(sql):
    with pytest.raises(SqlSafetyError):
        validate_read_only_sql(sql, dialect="mysql")


def test_readonly_guard_allows_cte_union_and_keywords_inside_string_literals():
    validate_read_only_sql(
        "WITH ids AS (SELECT 1 AS id) SELECT id FROM ids UNION ALL SELECT 2",
        dialect="mysql",
    )
    validate_read_only_sql("SELECT 'FOR UPDATE' AS note", dialect="mysql")


def test_sql_guard_enforces_database_wildcards_for_select_join_and_mutation():
    access = {
        "marketing_system_manage": {
            "tables": ["*"],
            "permissions": ["select", "insert", "update", "delete"],
        },
        "marketing_system_runtime": {
            "tables": ["*"],
            "permissions": ["select", "insert", "update", "delete"],
        },
    }
    validate_sql_statement(
        "SELECT m.id FROM campaign m JOIN marketing_system_runtime.task t ON t.id=m.task_id",
        expected_kind="select",
        default_database="marketing_system_manage",
        allowed_access=access,
    )
    validate_sql_statement(
        "UPDATE marketing_system_manage.campaign SET status='READY' WHERE id=1",
        expected_kind="update",
        target_table="marketing_system_manage.campaign",
        default_database="marketing_system_manage",
        allowed_access=access,
    )

    with pytest.raises(SqlSafetyError, match="未授权数据库"):
        validate_sql_statement(
            "SELECT * FROM unrelated.secret",
            expected_kind="select",
            default_database="marketing_system_manage",
            allowed_access=access,
        )


def test_sql_guard_enforces_exact_table_and_permission_boundaries():
    access = {
        "marketing_system_manage": {
            "tables": ["campaign"],
            "permissions": ["select"],
        }
    }

    with pytest.raises(SqlSafetyError, match="未授权表"):
        validate_sql_statement(
            "SELECT * FROM activity",
            expected_kind="select",
            default_database="marketing_system_manage",
            allowed_access=access,
        )
    with pytest.raises(SqlSafetyError, match="未授权 UPDATE"):
        validate_sql_statement(
            "UPDATE campaign SET status='READY' WHERE id=1",
            expected_kind="update",
            target_table="campaign",
            default_database="marketing_system_manage",
            allowed_access=access,
        )


@pytest.mark.parametrize(
    ("sql", "kind", "message"),
    [
        ("UPDATE activity SET status='READY'", "update", "必须包含 WHERE"),
        ("DELETE FROM activity", "delete", "必须包含 WHERE"),
        ("DROP TABLE activity", "delete", "类型与声明不一致"),
        ("INSERT INTO other(id) VALUES (1)", "insert", "目标表与声明不一致"),
        ("UPDATE activity SET status='READY' WHERE id=1; SELECT 1", "update", "多语句"),
    ],
)
def test_mutation_guard_rejects_unsafe_or_mismatched_sql(sql, kind, message):
    with pytest.raises(SqlSafetyError, match=message):
        validate_sql_statement(
            sql,
            expected_kind=kind,
            dialect="mysql",
            target_table="activity",
            default_database="test",
            allowed_access=TEST_DATABASE_ACCESS,
        )


def test_mutation_guard_accepts_declared_insert_update_delete():
    validate_sql_statement(
        "INSERT INTO activity(id, status) VALUES (:id, :status)",
        expected_kind="insert",
        dialect="mysql",
        target_table="activity",
        default_database="test",
        allowed_access=TEST_DATABASE_ACCESS,
    )
    validate_sql_statement(
        "UPDATE activity SET status=:status WHERE id=:id",
        expected_kind="update",
        dialect="mysql",
        target_table="activity",
        default_database="test",
        allowed_access=TEST_DATABASE_ACCESS,
    )
    validate_sql_statement(
        "DELETE FROM activity WHERE id=:id",
        expected_kind="delete",
        dialect="mysql",
        target_table="activity",
        default_database="test",
        allowed_access=TEST_DATABASE_ACCESS,
    )


def test_query_catalog_resolves_external_sql_and_enforces_typed_parameters(tmp_path):
    input_root = tmp_path / "input"
    query_root = input_root / "database-queries"
    sql_dir = query_root / "primary"
    sql_dir.mkdir(parents=True)
    (sql_dir / "activity.sql").write_text(
        "SELECT :activity_id AS activity_id, :limit_value AS limit_value",
        encoding="utf-8",
    )
    (query_root / "catalog.yaml").write_text(
        """queries:
  primary.activity_by_id:
    database: primary
    sql_path: primary/activity.sql
    parameters:
      activity_id: {required: true, type: string}
      limit_value: {required: true, type: integer}
    max_rows: 10
""",
        encoding="utf-8",
    )

    catalog = QueryCatalog.load([query_root], input_root)
    query = catalog.get("primary.activity_by_id")

    assert query.max_rows == 10
    assert query.bind_parameters({"activity_id": 123, "limit_value": "2"}) == {
        "activity_id": "123",
        "limit_value": 2,
    }
    with pytest.raises(QueryCatalogError, match="缺少必填参数"):
        query.bind_parameters({"activity_id": "A"})
    with pytest.raises(QueryCatalogError, match="未声明参数"):
        query.bind_parameters({"activity_id": "A", "limit_value": 1, "unsafe": True})


def test_query_catalog_rejects_placeholder_contract_mismatch(tmp_path):
    input_root = tmp_path / "input"
    query_root = input_root / "queries"
    query_root.mkdir(parents=True)
    (query_root / "query.sql").write_text("SELECT :actual", encoding="utf-8")
    (query_root / "catalog.yaml").write_text(
        """queries:
  mismatch:
    database: primary
    sql_path: query.sql
    parameters:
      declared: {type: string}
""",
        encoding="utf-8",
    )

    with pytest.raises(QueryCatalogError, match="参数契约不一致"):
        QueryCatalog.load([query_root], input_root)


def test_query_catalog_loads_explicit_named_mutation_contract(tmp_path):
    input_root = tmp_path / "input"
    query_root = input_root / "queries"
    query_root.mkdir(parents=True)
    (query_root / "cleanup.sql").write_text(
        "DELETE FROM activity WHERE id=:activity_id", encoding="utf-8"
    )
    (query_root / "catalog.yaml").write_text(
        """queries:
  primary.cleanup_activity:
    database: primary
    kind: delete
    target_table: activity
    sql_path: cleanup.sql
    parameters:
      activity_id: {type: integer}
    max_affected_rows: 1
""",
        encoding="utf-8",
    )

    mutation = QueryCatalog.load([query_root], input_root).get("primary.cleanup_activity")

    assert mutation.kind == "delete"
    assert mutation.target_table == "activity"
    assert mutation.max_affected_rows == 1


def test_executor_uses_bound_parameters_and_normalizes_rows():
    executor = _executor(
        "SELECT :value AS id, 'RUNNING' AS status",
        parameters={"value": QueryParameter(type="integer")},
    )

    result = executor.execute("test.query", {"value": "7"})

    assert result.row_count == 1
    assert result.rows == [{"id": 7, "status": "RUNNING"}]
    assert result.parameters == {"value": 7}


def test_executor_fails_instead_of_silently_truncating_rows():
    executor = _executor("SELECT 1 AS id UNION ALL SELECT 2 AS id", max_rows=1)

    with pytest.raises(QueryRowLimitExceeded, match="超过最大行数"):
        executor.execute("test.query")


def _mutation_executor(sql, kind, *, max_affected_rows=100, allow_mutations=True):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE activity (id INTEGER PRIMARY KEY, status TEXT)"))
    mutation = NamedQuery(
        query_id=f"test.{kind}",
        database="test",
        sql_path=Path(f"{kind}.sql"),
        sql=sql,
        parameters={
            name: QueryParameter(type="integer" if name == "id" else "string")
            for name in {"id", "status"} if f":{name}" in sql
        },
        kind=kind,
        target_table="activity",
        max_affected_rows=max_affected_rows,
    )
    registry = _StaticRegistry(
        engine,
        max_affected_rows=max_affected_rows,
        allow_mutations=allow_mutations,
    )
    return QueryExecutor(registry, QueryCatalog({mutation.query_id: mutation})), engine


def test_executor_commits_insert_update_delete_with_affected_row_audit():
    insert, engine = _mutation_executor(
        "INSERT INTO activity(id, status) VALUES (:id, :status)", "insert"
    )
    inserted = insert.execute_mutation("test.insert", {"id": 1, "status": "NEW"})
    update_query = NamedQuery(
        "test.update", "test", Path("update.sql"),
        "UPDATE activity SET status=:status WHERE id=:id",
        {"id": QueryParameter(type="integer"), "status": QueryParameter(type="string")},
        kind="update", target_table="activity", max_affected_rows=1,
    )
    delete_query = NamedQuery(
        "test.delete", "test", Path("delete.sql"), "DELETE FROM activity WHERE id=:id",
        {"id": QueryParameter(type="integer")}, kind="delete", target_table="activity",
        max_affected_rows=1,
    )
    executor = QueryExecutor(insert.registry, QueryCatalog({
        update_query.query_id: update_query,
        delete_query.query_id: delete_query,
    }))
    updated = executor.execute_mutation("test.update", {"id": 1, "status": "READY"})
    deleted = executor.execute_mutation("test.delete", {"id": 1})

    assert (inserted.affected_rows, updated.affected_rows, deleted.affected_rows) == (1, 1, 1)
    assert all(result.committed for result in (inserted, updated, deleted))
    with engine.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM activity")).scalar_one() == 0


def test_mutation_row_limit_rolls_back_transaction():
    executor, engine = _mutation_executor(
        "UPDATE activity SET status=:status WHERE id > 0", "update", max_affected_rows=1
    )
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO activity(id, status) VALUES (1, 'NEW'), (2, 'NEW')"))

    with pytest.raises(MutationRowLimitExceeded, match="超过最大影响行数"):
        executor.execute_mutation("test.update", {"status": "READY"})

    with engine.connect() as connection:
        statuses = connection.execute(text("SELECT status FROM activity ORDER BY id")).scalars().all()
    assert statuses == ["NEW", "NEW"]


def test_mutation_requires_explicit_write_enablement():
    executor, _ = _mutation_executor(
        "DELETE FROM activity WHERE id=:id", "delete", allow_mutations=False
    )
    with pytest.raises(DatabaseQueryError, match="未授权 DELETE"):
        executor.execute_mutation("test.delete", {"id": 1})


def test_database_assertions_and_tenacity_polling():
    results = iter([
        QueryResult("test.query", "test", {}, [], 0, 1.0),
        QueryResult("test.query", "test", {}, [{"status": "RUNNING"}], 1, 1.0),
    ])

    class EventuallyReadyExecutor:
        def execute(self, query_id, parameters):
            return next(results)

    assertion = {"type": "row_count", "operator": "==", "expected": 1}
    result, attempts = poll_until_assertion(
        EventuallyReadyExecutor(), "test.query", {}, assertion, 0.1, 0.001
    )

    assert attempts == 2
    assert result.rows[0]["status"] == "RUNNING"
    assert_query_result(
        result,
        {"type": "jsonpath_equals", "jsonpath": "$[0].status", "expected": "RUNNING"},
    )


def test_database_evidence_has_no_sql_or_url_and_redacts_sensitive_parameters():
    result = QueryResult(
        "primary.activity",
        "primary",
        {"token": "secret", "activity_id": "A-1"},
        [{"id": 1}, {"id": 2}],
        2,
        3.2,
    )

    evidence = build_query_evidence(result, evidence_max_rows=1, config=RedactionConfig())

    assert evidence["parameters"]["token"] == "***REDACTED***"
    assert evidence["rows"] == [{"id": 1}]
    assert evidence["evidence_rows_truncated"] is True
    assert "sql" not in evidence
    assert "url" not in evidence

    mutation = MutationResult(
        "primary.cleanup", "delete", "primary", "activity",
        {"token": "secret", "id": 1}, 1, 2.1, True,
    )
    mutation_evidence = build_mutation_evidence(mutation, config=RedactionConfig())
    assert mutation_evidence["parameters"]["token"] == "***REDACTED***"
    assert mutation_evidence["affected_rows"] == 1
    assert "sql" not in mutation_evidence
    assert "url" not in mutation_evidence
    assert_mutation_result(mutation, {"operator": "==", "expected": 1})


def test_sql_query_data_source_maps_named_query_rows_to_table():
    class Runtime:
        def execute(self, query_id, parameters):
            assert query_id == "primary.ready"
            assert parameters == {"scene": "ACTIVITY_PRICE"}
            return QueryResult(query_id, "primary", parameters, [{"id": 1}], 1, 1.0)

    data = _load_source(
        {
            "name": "ready_activity_templates",
            "type": "sql_query",
            "query_id": "primary.ready",
            "parameters": {"scene": "ACTIVITY_PRICE"},
            "table": "ready_activity_templates",
        },
        database_runtime=Runtime(),
    )

    assert data["tables"]["ready_activity_templates"] == [{"id": 1}]
    assert data["value_pools"]["id"] == [1]


def test_workspace_model_accepts_direct_instance_credentials_and_database_access():
    model = WorkspaceConfigModel.model_validate({
        "workspace": {"root": "/tmp/workspace", "project_name": "测试项目", "requirement_name": "测试需求"},
        "inputs": {"openapi": "openapi", "database_queries": "database-queries"},
        "environment": {"name": "test", "kind": "test", "base_url": "https://example.test"},
        "databases": {
            "marketing": {
                "url": "jdbc:mysql://db.test:3306/",
                "username": "tester",
                "password": "direct-secret",
                "access": {
                    "marketing_system_manage": {
                        "tables": ["*"],
                        "permissions": ["select", "insert", "update", "delete"],
                    }
                },
            }
        },
        "data_sources": [{
            "name": "ready",
            "type": "sql_query",
            "query_id": "marketing_system_manage.ready",
            "parameters": {"scene": "ACTIVITY_PRICE"},
            "table": "ready",
        }],
    })

    dumped = model.model_dump(mode="python", exclude_none=True)
    database = dumped["databases"]["marketing"]
    assert database["url"] == "jdbc:mysql://db.test:3306/"
    assert database["password"].get_secret_value() == "direct-secret"
    assert "direct-secret" not in repr(model)


def test_workspace_model_rejects_old_environment_database_contract():
    base = {
        "workspace": {"root": "/tmp/workspace", "project_name": "测试项目", "requirement_name": "测试需求"},
        "inputs": {"openapi": "openapi"},
        "environment": {"name": "test", "kind": "test", "base_url": "https://example.test"},
        "databases": {"primary": {"url_env": "READ_URL", "write_enabled": True}},
    }
    with pytest.raises(ValueError, match="url_env|write_enabled"):
        WorkspaceConfigModel.model_validate(base)


def test_workspace_model_rejects_database_owned_by_multiple_instances():
    base = {
        "workspace": {"root": "/tmp/workspace", "project_name": "测试项目", "requirement_name": "测试需求"},
        "inputs": {"openapi": "openapi"},
        "environment": {"name": "test", "kind": "test", "base_url": "https://example.test"},
        "databases": {
            name: {
                "url": f"mysql://{name}.test:3306/",
                "username": "tester",
                "password": "secret",
                "access": {
                    "shared_database": {
                        "tables": ["*"],
                        "permissions": ["select"],
                    }
                },
            }
            for name in ("first", "second")
        },
    }

    with pytest.raises(ValueError, match="同时归属于实例"):
        WorkspaceConfigModel.model_validate(base)


def test_workspace_model_rejects_ambiguous_wildcard_and_jdbc_database_path():
    base = {
        "workspace": {"root": "/tmp/workspace", "project_name": "测试项目", "requirement_name": "测试需求"},
        "inputs": {"openapi": "openapi"},
        "environment": {"name": "test", "kind": "test", "base_url": "https://example.test"},
        "databases": {
            "primary": {
                "url": "jdbc:mysql://db.test:3306/embedded_database",
                "username": "tester",
                "password": "secret",
                "access": {
                    "test": {
                        "tables": ["*", "activity"],
                        "permissions": ["select"],
                    }
                },
            }
        },
    }

    with pytest.raises(ValueError, match=r"只声明 MySQL 实例|使用 \*"):
        WorkspaceConfigModel.model_validate(base)


def test_bound_operation_and_compiler_support_database_assertions():
    raw = {
        "sequence": 1,
        "source_id": "source",
        "operation_id": "createActivity",
        "method": "POST",
        "path": "/activities",
        "case_id": "activity.create",
        "database_assertions": [{
            "query_id": "primary.activity_by_id",
            "parameters": {"activity_id": "{{ activityId }}"},
            "assertion": {"type": "row_count", "operator": "==", "expected": 1},
            "eventually": {"timeout_seconds": 60, "interval_seconds": 2},
            "extracts": [{"jsonpath": "$[0].id", "parameter": "databaseActivityId"}],
        }],
    }

    operation = BoundOperation.model_validate(raw)
    compiled = _compile_database_assertion(raw["database_assertions"][0])

    assert operation.database_assertions[0].query_id == "primary.activity_by_id"
    assert compiled == [
        '在 60 秒内每 2 秒轮询数据库命名查询 "primary.activity_by_id"，参数为 \'{"activity_id":"{{ activityId }}"}\'，直到行数 == 1',
        '保存数据库查询字段 "$[0].id" 为 "databaseActivityId"',
    ]


def test_bound_operation_and_compiler_support_database_mutations():
    raw = {
        "sequence": 1,
        "source_id": "source",
        "operation_id": "createActivity",
        "method": "POST",
        "path": "/activities",
        "case_id": "activity.create",
        "database_mutations": [{
            "mutation_id": "primary.cleanup_activity",
            "phase": "after",
            "parameters": {"activity_id": "{{ activityId }}"},
            "assertion": {"operator": "==", "expected": 1},
        }],
    }
    operation = BoundOperation.model_validate(raw)
    compiled = _compile_database_mutation(raw["database_mutations"][0])

    assert operation.database_mutations[0].mutation_id == "primary.cleanup_activity"
    assert compiled == [
        '当 执行数据库命名变更 "primary.cleanup_activity"，参数为 \'{"activity_id":"{{ activityId }}"}\'',
        "那么 数据库变更影响行数应 == 1",
    ]


def test_engine_registry_error_never_echoes_direct_credentials():
    registry = EngineRegistry({
        "primary": {
            "url": "not-a-mysql-url",
            "username": "tester",
            "password": "super-secret",
            "access": {"test": {"tables": ["*"], "permissions": ["select"]}},
        }
    })

    with pytest.raises(DatabaseConfigurationError) as raised:
        registry.get("test")

    assert "super-secret" not in str(raised.value)


def test_engine_registry_builds_database_url_and_enforces_permissions(monkeypatch):
    captured = {}

    class FakeEngine:
        def dispose(self):
            return None

    def fake_create_engine(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return FakeEngine()

    monkeypatch.setattr("bdd_framework.database.engine_registry.create_engine", fake_create_engine)
    registry = EngineRegistry({
        "marketing": {
            "url": "jdbc:mysql://db.test:3307/",
            "username": "tester",
            "password": "super-secret",
            "access": {
                "marketing_system_manage": {
                    "tables": ["*"],
                    "permissions": ["select"],
                }
            },
        }
    })

    registry.get("marketing_system_manage")

    assert captured["url"].drivername == "mysql+pymysql"
    assert captured["url"].host == "db.test"
    assert captured["url"].port == 3307
    assert captured["url"].database == "marketing_system_manage"
    assert "super-secret" not in str(captured["url"])
    with pytest.raises(DatabaseConfigurationError, match="未授权数据写入"):
        registry.get("marketing_system_manage", access="write")
