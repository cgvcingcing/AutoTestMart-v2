from __future__ import annotations

import builtins
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace

from bdd_framework.behave_support import database_steps, environment
from bdd_framework.database.executor import MutationResult, QueryResult


def test_database_steps_module_loads_without_optional_database_dependencies(monkeypatch):
    module_path = Path(database_steps.__file__)
    blocked_roots = {"sqlalchemy", "sqlglot", "tenacity", "pymysql"}
    real_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name.split(".", 1)[0] in blocked_roots or name.startswith("bdd_framework.database"):
            raise ModuleNotFoundError(f"blocked optional dependency: {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    spec = importlib.util.spec_from_file_location("_database_steps_optional_dependency_test", module_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)

    assert callable(module.step_execute_named_query)


class _Runtime:
    def __init__(self):
        self.calls = []
        self.closed = False

    def execute(self, query_id, parameters):
        self.calls.append((query_id, parameters))
        return QueryResult(
            query_id=query_id,
            database="primary",
            parameters=parameters,
            rows=[{"id": 99, "biz_status": "RUNNING"}],
            row_count=1,
            duration_ms=2.5,
        )

    def execute_mutation(self, mutation_id, parameters):
        self.calls.append((mutation_id, parameters))
        return MutationResult(
            mutation_id=mutation_id,
            kind="delete",
            database="primary",
            target_table="activity",
            parameters=parameters,
            affected_rows=1,
            duration_ms=1.5,
            committed=True,
        )

    def evidence_max_rows(self, database):
        assert database == "primary"
        return 10

    def close(self):
        self.closed = True


def _context(workspace_factory):
    workspace_factory()
    context = SimpleNamespace()
    environment.before_all(context)
    scenario = SimpleNamespace(name="activity lifecycle", effective_tags=["SCN-ACTIVITY-001"])
    environment.before_scenario(context, scenario)
    context.ai_bdd["database_runtime"] = _Runtime()
    return context


def test_database_steps_render_runtime_parameters_assert_and_extract(monkeypatch, workspace_factory):
    monkeypatch.setattr(database_steps, "attach_json", lambda *args, **kwargs: None)
    context = _context(workspace_factory)
    context.ai_bdd["params"]["activityId"] = "ACT-100"

    database_steps.step_execute_named_query(
        context,
        "primary.activity_by_id",
        '{"activity_id":"{{ activityId }}"}',
    )
    database_steps.step_assert_database_row_count(context, "==", 1)
    database_steps.step_assert_database_jsonpath(context, "$[0].biz_status", '"RUNNING"')
    database_steps.step_save_database_field(context, "$[0].id", "databaseActivityId")

    runtime = context.ai_bdd["database_runtime"]
    assert runtime.calls == [
        ("primary.activity_by_id", {"activity_id": "ACT-100"})
    ]
    assert context.ai_bdd["params"]["databaseActivityId"] == 99
    assert context.ai_bdd["database_evidence"][0]["query_id"] == "primary.activity_by_id"
    assert context.ai_bdd["database_evidence"][0]["assertion"]["type"] == "jsonpath_equals"
    assert context.scenario_state["database_queries"]


def test_database_mutation_steps_render_parameters_assert_and_record_audit(monkeypatch, workspace_factory):
    monkeypatch.setattr(database_steps, "attach_json", lambda *args, **kwargs: None)
    context = _context(workspace_factory)
    context.ai_bdd["params"]["activityId"] = "ACT-100"

    database_steps.step_execute_named_mutation(
        context,
        "primary.cleanup_activity",
        '{"activity_id":"{{ activityId }}"}',
    )
    database_steps.step_assert_database_affected_rows(context, "==", 1)

    assert context.ai_bdd["database_runtime"].calls == [
        ("primary.cleanup_activity", {"activity_id": "ACT-100"})
    ]
    evidence = context.ai_bdd["database_mutation_evidence"][0]
    assert evidence["mutation_id"] == "primary.cleanup_activity"
    assert evidence["committed"] is True
    assert evidence["assertion"] == {"operator": "==", "expected": 1}
    assert context.scenario_state["database_mutations"]


def test_environment_keeps_database_evidence_separate_from_http_execution_records(workspace_factory):
    context = _context(workspace_factory)

    assert context.scenario_state["steps"] == []
    assert context.scenario_state["database_queries"] == []
    assert context.scenario_state["database_mutations"] == []
    assert context.ai_bdd["executions"] == []
    assert context.ai_bdd["database_evidence"] == []
    assert context.ai_bdd["database_mutation_evidence"] == []
