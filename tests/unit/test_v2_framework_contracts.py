from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner
from openapi_spec_validator.validation.exceptions import DuplicateOperationIDError

from bdd_framework.binding.quality import build_binding_trace_rows
from bdd_framework.application.report_service import generate_quality_reports
from bdd_framework.config.workspace import load_workspace_config
from bdd_framework.domain import ExecutionRecord, seal_binding_payload
from bdd_framework.bdd.compiler import BindingCompilationError, compile_bindings
from bdd_framework.openapi.generator import generate_from_openapi
from bdd_framework.openapi.index import build_operation_index
from bdd_framework.bdd.parser import parse_feature_file
from bdd_framework.infrastructure.yaml import dump_yaml, load_yaml
from bdd_framework.cli import main


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_repository_contains_no_embedded_business_test_assets():
    for relative_path in (
        "api_specs",
        "docs_prd",
        "features",
        "reports/quality_coverage",
        "scripts",
        "test_data",
        "requirements-bdd.txt",
        "需求描述文档模板.md",
    ):
        assert not (REPOSITORY_ROOT / relative_path).exists(), relative_path


def test_repository_contains_no_obsolete_root_framework_modules():
    for module in (
        "ai_pipeline.py",
        "artifact_config.py",
        "assertion.py",
        "case_loader.py",
        "data_generator.py",
        "data_resolver.py",
        "data_sources.py",
        "env_loader.py",
        "extractor.py",
        "openapi_generator.py",
        "openapi_index.py",
        "openapi_naming.py",
        "paths.py",
        "quality_report.py",
        "request_runner.py",
        "scenario_parser.py",
        "schema_validator.py",
        "template.py",
        "trace_matrix.py",
        "yaml_utils.py",
    ):
        assert not (REPOSITORY_ROOT / "bdd_framework" / module).exists(), module


def test_report_cli_has_no_legacy_mode():
    result = CliRunner().invoke(main, ["report", "--help"])

    assert result.exit_code == 0
    assert "--legacy" not in result.output


def test_explicit_execution_summary_requires_run_identity(workspace_factory):
    roots = workspace_factory()
    workspace = load_workspace_config()

    with pytest.raises(ValueError, match="必须同时提供 run_id"):
        generate_quality_reports(
            workspace,
            execution_summary_path=roots["runtime"] / "summary.yaml",
        )


def test_duplicate_operation_id_in_one_source_is_rejected(workspace_factory):
    workspace_factory(
        openapi="""openapi: 3.0.3
info: {title: Duplicate, version: 1.0.0}
paths:
  /first:
    get:
      operationId: duplicateOperation
      responses: {'200': {description: OK}}
  /second:
    post:
      operationId: duplicateOperation
      responses: {'201': {description: Created}}
"""
    )

    with pytest.raises(DuplicateOperationIDError, match="not unique"):
        build_operation_index()


def test_same_operation_id_across_sources_requires_source_id(workspace_factory):
    roots = workspace_factory()
    (roots["openapi"] / "secondary.openapi.yaml").write_text(
        """openapi: 3.0.3
info: {title: Secondary, version: 1.0.0}
paths:
  /health:
    get:
      operationId: getPing
      responses: {'200': {description: OK}}
""",
        encoding="utf-8",
    )
    operations = build_operation_index()
    matches = [item for item in operations if item.operation_id == "getPing"]

    assert len(matches) == 2
    with pytest.raises(ValueError, match="请指定 source_id"):
        generate_from_openapi(operation_id="getPing")
    selected = generate_from_openapi(operation_id="getPing", source_id=matches[0].source_id)
    assert len(selected) == 1


def test_generated_operation_identity_is_stable_without_operation_id(workspace_factory):
    workspace_factory(
        openapi="""openapi: 3.0.3
info: {title: Generated identity, version: 1.0.0}
paths:
  /items/{itemId}:
    get:
      parameters:
        - in: path
          name: itemId
          required: true
          schema: {type: string}
      responses: {'200': {description: OK}}
"""
    )

    first = build_operation_index()[0].identity
    second = build_operation_index()[0].identity

    assert first == second
    assert first.operation_id.startswith("generated_get_")


def test_binding_operation_and_case_identity_mismatch_blocks_compilation(workspace_factory):
    roots = workspace_factory(openapi=_two_operation_openapi())
    artifacts = generate_from_openapi()
    cases = {
        load_yaml(item.case_path)["cases"][item.case_id]["openapi"]["operation_id"]: item
        for item in artifacts
    }
    first_case = load_yaml(cases["firstOperation"].case_path)["cases"][cases["firstOperation"].case_id]
    _write_confirmed_binding(
        roots,
        [
            {
                "sequence": 1,
                **first_case["openapi"],
                "case_id": cases["secondOperation"].case_id,
            }
        ],
    )

    with pytest.raises(BindingCompilationError, match="operation 不一致"):
        compile_bindings(roots["generated"] / "bindings", roots["generated"] / "executable-features")


def test_dataset_owned_by_another_case_blocks_compilation(workspace_factory):
    roots = workspace_factory(openapi=_two_operation_openapi())
    artifacts = generate_from_openapi()
    by_operation = {}
    for item in artifacts:
        case = load_yaml(item.case_path)["cases"][item.case_id]
        by_operation[case["openapi"]["operation_id"]] = (item, case)
    first_artifact, first_case = by_operation["firstOperation"]
    second_artifact, _ = by_operation["secondOperation"]
    _write_confirmed_binding(
        roots,
        [
            {
                "sequence": 1,
                **first_case["openapi"],
                "case_id": first_artifact.case_id,
                "dataset_id": second_artifact.dataset_ids[0],
            }
        ],
    )

    with pytest.raises(BindingCompilationError, match="属于"):
        compile_bindings(roots["generated"] / "bindings", roots["generated"] / "executable-features")


def test_same_case_with_two_datasets_keeps_execution_sequences_isolated(workspace_factory):
    roots = workspace_factory()
    artifact = generate_from_openapi()[0]
    case = load_yaml(artifact.case_path)["cases"][artifact.case_id]
    dataset_document = load_yaml(artifact.dataset_path)
    first_dataset_id = artifact.dataset_ids[0]
    second_dataset_id = f"{artifact.case_id}.secondary"
    dataset_document["datasets"][second_dataset_id] = {
        **dataset_document["datasets"][first_dataset_id],
        "title": "secondary",
    }
    dump_yaml(artifact.dataset_path, dataset_document)
    _write_confirmed_binding(
        roots,
        [
            {
                "sequence": 1,
                **case["openapi"],
                "case_id": artifact.case_id,
                "dataset_id": first_dataset_id,
            },
            {
                "sequence": 2,
                **case["openapi"],
                "case_id": artifact.case_id,
                "dataset_id": second_dataset_id,
            },
        ],
    )
    summary = roots["reports"] / "execution.yaml"
    dump_yaml(
        summary,
        {
            "executions": [
                ExecutionRecord(
                    execution_id="execution-one",
                    scenario_id="SCN-STRICT-001",
                    scenario_instance_id="SCN-STRICT-001",
                    operation_sequence=1,
                    operation=case["openapi"],
                    case_id=artifact.case_id,
                    dataset_id=first_dataset_id,
                    scenario_status="passed",
                    http_status_code=200,
                    framework_version="2.0.0",
                ).model_dump(mode="json"),
                ExecutionRecord(
                    execution_id="execution-two",
                    scenario_id="SCN-STRICT-001",
                    scenario_instance_id="SCN-STRICT-001",
                    operation_sequence=2,
                    operation=case["openapi"],
                    case_id=artifact.case_id,
                    dataset_id=second_dataset_id,
                    scenario_status="failed",
                    http_status_code=503,
                    framework_version="2.0.0",
                ).model_dump(mode="json"),
            ]
        },
    )

    rows = build_binding_trace_rows(roots["generated"] / "bindings", summary)

    assert [(row["operation_sequence"], row["dataset_id"], row["execution_id"], row["execution_status"]) for row in rows] == [
        (1, first_dataset_id, "execution-one", "passed"),
        (2, second_dataset_id, "execution-two", "failed"),
    ]


def test_official_gherkin_parser_preserves_rule_background_docstring_and_table(tmp_path: Path):
    feature = tmp_path / "rich.feature"
    feature.write_text(
        '''# language: zh-CN
@feature-tag
功能: 结构化语法
  背景:
    假如 已登录

  @rule-tag
  规则: 查询规则
    背景:
      假如 已选择租户

    @SCN-RICH-001 @REQ-RICH
    场景大纲: 查询项目
      当 提交查询条件
        """json
        {"keyword": "<keyword>"}
        """
      那么 返回以下字段
        | name | value |
        | id   | 1     |

      例子:
        | keyword |
        | phone   |
''',
        encoding="utf-8",
    )

    scenario = parse_feature_file(feature)[0]

    assert scenario.rule_name == "查询规则"
    assert scenario.background_steps == ["假如 已登录", "假如 已选择租户"]
    assert scenario.scenario_kind == "outline"
    assert scenario.examples == [{"keyword": "phone"}]
    assert {"@feature-tag", "@rule-tag", "@SCN-RICH-001", "@REQ-RICH"}.issubset(scenario.tags)
    assert '{"keyword": "<keyword>"}' in scenario.steps[0]
    assert "name | value" in scenario.steps[1]


def _write_confirmed_binding(roots: dict[str, Path], operations: list[dict]) -> None:
    binding_dir = roots["generated"] / "bindings"
    binding_dir.mkdir(parents=True, exist_ok=True)
    binding = {
        "requirement": {"requirement_ids": ["REQ-STRICT"]},
        "scenario": {
            "scenario_id": "SCN-STRICT-001",
            "name": "strict identity",
            "source_file": "strict.feature",
        },
        "automation_scope": "api",
        "binding_status": "candidate",
        "operations": operations,
    }
    sealed = seal_binding_payload(
        binding,
        reviewer="reviewer",
        confirmed_at="2026-07-13",
        notes="identity reviewed",
    )
    dump_yaml(
        binding_dir / "strict.bindings.yaml",
        {
            "version": "2.0",
            "schema_version": "2.0",
            "framework_version": "2.0.0",
            "source_feature": "strict.feature",
            "bindings": [sealed],
        },
    )


def _two_operation_openapi() -> str:
    return """openapi: 3.0.3
info: {title: Two operations, version: 1.0.0}
paths:
  /first:
    get:
      operationId: firstOperation
      responses: {'200': {description: OK}}
  /second:
    post:
      operationId: secondOperation
      responses: {'201': {description: Created}}
"""
