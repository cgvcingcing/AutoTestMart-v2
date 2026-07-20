from __future__ import annotations

from pathlib import Path
import subprocess
import sys

import pytest

from bdd_framework.bdd.classifier import API_SCOPE, E2E_PENDING_SCOPE, UNRESOLVED_SCOPE, classify_scenario
from bdd_framework.behave_support import install_behave_support
from bdd_framework.binding.quality import _candidate_for_operation, build_binding_trace_rows
from bdd_framework.bdd.compiler import BindingCompilationError, compile_bindings
from bdd_framework.openapi.index import build_operation_index
from bdd_framework.openapi.generator import generate_from_openapi
from bdd_framework.binding.generator import generate_bindings
from bdd_framework.binding.repository import load_binding_documents
from bdd_framework.bdd.parser import parse_feature_file
from bdd_framework.config.workspace import configure_workspace
from bdd_framework.config.models import ClassificationConfig
from bdd_framework.infrastructure.yaml import dump_yaml, load_yaml
from bdd_framework.reporting.quality import write_coverage_summary, write_trace_matrix_csv
from bdd_framework.domain import seal_binding_payload


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _seal_binding_in_place(binding: dict) -> None:
    binding.setdefault("requirement", {"requirement_ids": ["REQ-TEST"]})
    review = binding.get("review", {})
    sealed = seal_binding_payload(
        binding,
        reviewer=review.get("confirmed_by", "tester"),
        confirmed_at=review.get("confirmed_at", "2026-07-10T00:00:00Z"),
        notes=review.get("notes", "approved"),
    )
    binding.clear()
    binding.update(sealed)


def _seal_document(document: dict) -> dict:
    for binding in document.get("bindings", []):
        if binding.get("binding_status") == "confirmed":
            _seal_binding_in_place(binding)
    return document


def test_report_candidate_lookup_uses_complete_operation_identity():
    binding = {
        "operation_candidates": [
            {
                "source_id": "catalog-a",
                "operation_id": "getItem",
                "method": "GET",
                "path": "/legacy/items/{itemId}",
                "confidence": "low",
            },
            {
                "source_id": "catalog-b",
                "operation_id": "getItem",
                "method": "GET",
                "path": "/items/{itemId}",
                "confidence": "high",
            },
        ]
    }
    operation = {
        "source_id": "catalog-b",
        "operation_id": "getItem",
        "method": "get",
        "path": "/items/{itemId}",
        "case_id": "api.catalog_b_get_item",
    }

    candidate = _candidate_for_operation(binding, operation)

    assert candidate["source_id"] == "catalog-b"
    assert candidate["confidence"] == "high"


def test_parser_inherits_feature_tags_and_rejects_mixed_ui_api(tmp_path):
    feature = tmp_path / "mixed.feature"
    feature.write_text(
        """# language: zh-CN
@api @frontend
功能: 商品查询
  @SCN-MIXED-001 @REQ-001
  场景: 页面展示接口结果
    当 用户打开商品页面
    那么 接口返回商品字段
    并且 页面展示商品名称
""",
        encoding="utf-8",
    )

    scenario = parse_feature_file(feature)[0]
    classification = classify_scenario(scenario, settings=ClassificationConfig())

    assert scenario.scenario_id == "SCN-MIXED-001"
    assert scenario.requirement_ids == ["REQ-001"]
    assert scenario.tags[:2] == ["@api", "@frontend"]
    assert classification.scope == UNRESOLVED_SCOPE


def test_ui_only_scenario_is_kept_for_future_e2e(tmp_path):
    feature = tmp_path / "ui.feature"
    feature.write_text(
        """# language: zh-CN
功能: 页面文案
  @SCN-UI-001 @e2e-pending
  场景: 展示欢迎文案
    当 用户打开页面
    那么 页面展示欢迎文案
""",
        encoding="utf-8",
    )

    classification = classify_scenario(
        parse_feature_file(feature)[0],
        settings=ClassificationConfig(),
    )

    assert classification.scope == E2E_PENDING_SCOPE


def test_ascii_ui_keyword_does_not_match_inside_equivalence_tag(tmp_path):
    feature = tmp_path / "equivalence.feature"
    feature.write_text(
        """# language: zh-CN
功能: 价格边界校验
  @SCN-API-001 @api @equivalence
  场景: 校验折扣值边界
    当 调用价格接口提交边界折扣值
    那么 接口返回对应校验结果
""",
        encoding="utf-8",
    )

    classification = classify_scenario(
        parse_feature_file(feature)[0],
        settings=ClassificationConfig(),
    )

    assert classification.scope == API_SCOPE


def test_standalone_ascii_ui_keyword_still_blocks_api_classification(tmp_path):
    feature = tmp_path / "standalone-ui.feature"
    feature.write_text(
        """# language: zh-CN
功能: 价格结果校验
  @SCN-MIXED-UI-001 @api
  场景: 同时校验接口与 UI 结果
    当 调用价格接口
    那么 接口返回价格且 UI 保持一致
""",
        encoding="utf-8",
    )

    classification = classify_scenario(
        parse_feature_file(feature)[0],
        settings=ClassificationConfig(),
    )

    assert classification.scope == UNRESOLVED_SCOPE


def test_multiple_explicit_scope_tags_are_rejected(tmp_path):
    feature = tmp_path / "multiple-scopes.feature"
    feature.write_text(
        """# language: zh-CN
@api @unresolved
功能: 冲突范围
  @SCN-SCOPE-001
  场景: 同时声明两个范围
    当 执行操作
""",
        encoding="utf-8",
    )

    classification = classify_scenario(
        parse_feature_file(feature)[0],
        settings=ClassificationConfig(),
    )

    assert classification.scope == UNRESOLVED_SCOPE
    assert any("必须且只能标记一个" in reason for reason in classification.reasons)


def test_duplicate_scenario_ids_across_design_inputs_are_rejected(workspace_factory):
    roots = workspace_factory()
    first = roots["inputs"] / "design-a"
    second = roots["inputs"] / "design-b"
    first.mkdir()
    second.mkdir()
    feature = _ping_design_feature()
    (first / "first.feature").write_text(feature, encoding="utf-8")
    (second / "second.feature").write_text(feature.replace("服务状态", "重复服务状态"), encoding="utf-8")

    with pytest.raises(ValueError, match="Scenario ID 必须在全部设计输入中唯一"):
        generate_bindings([first, second], roots["generated"] / "bindings")


def test_duplicate_scenario_ids_across_binding_documents_are_rejected(tmp_path):
    binding_dir = tmp_path / "bindings"
    binding_dir.mkdir()
    document = _minimal_confirmed_binding_document()
    dump_yaml(binding_dir / "first.bindings.yaml", document)
    dump_yaml(binding_dir / "second.bindings.yaml", document)

    with pytest.raises(ValueError, match="Binding Scenario ID 必须全局唯一"):
        load_binding_documents(binding_dir)


def test_binding_generation_preserves_confirmed_review(workspace_factory):
    roots = workspace_factory()
    design_dir = roots["bdd_design"]
    binding_dir = roots["generated"] / "bindings"
    design_dir.mkdir(parents=True, exist_ok=True)
    (design_dir / "ping.feature").write_text(_ping_design_feature(), encoding="utf-8")

    operations = build_operation_index(roots["inputs"] / "openapi")
    result = generate_bindings(design_dir, binding_dir, operations)[0]
    document = load_yaml(result.path)
    binding = document["bindings"][0]
    assert binding["binding_status"] == "candidate"
    assert binding["operation_candidates"][0]["operation_id"] == "getPing"

    binding["operations"] = [
        {
            "sequence": 1,
            **{
                key: binding["operation_candidates"][0][key]
                for key in ("source_id", "operation_id", "method", "path")
            },
            "case_id": "api.ping",
            "dataset_id": "api.ping.positive",
            "assertions": [{"type": "status_code", "expected": 200}, {"type": "schema"}],
        }
    ]
    binding["review"] = {"confirmed_by": "tester", "confirmed_at": "2026-07-10", "notes": "approved"}
    _seal_binding_in_place(binding)
    dump_yaml(result.path, document)

    generate_bindings(design_dir, binding_dir, operations)
    refreshed = load_yaml(result.path)["bindings"][0]
    assert refreshed["binding_status"] == "confirmed"
    assert refreshed["operations"][0]["case_id"] == "api.ping"
    assert refreshed["review"]["confirmed_by"] == "tester"


def test_binding_fingerprint_change_invalidates_confirmation(workspace_factory):
    roots = workspace_factory()
    design = roots["bdd_design"] / "ping.feature"
    design.write_text(_ping_design_feature(), encoding="utf-8")
    binding_dir = roots["generated"] / "bindings"
    result = generate_bindings(roots["bdd_design"], binding_dir)[0]
    document = load_yaml(result.path)
    binding = document["bindings"][0]
    binding["operations"] = [
        {
            "sequence": 1,
            **{
                key: binding["operation_candidates"][0][key]
                for key in ("source_id", "operation_id", "method", "path")
            },
            "case_id": "api.ping",
        }
    ]
    binding["review"] = {"confirmed_by": "tester", "confirmed_at": "2026-07-10", "notes": "approved"}
    _seal_binding_in_place(binding)
    dump_yaml(result.path, document)
    design.write_text(_ping_design_feature().replace("响应状态码为200", "响应状态码为201"), encoding="utf-8")

    generate_bindings(roots["bdd_design"], binding_dir)
    refreshed = load_yaml(result.path)["bindings"][0]

    assert refreshed["binding_status"] != "confirmed"
    assert any("重新评审" in reason for reason in refreshed["unresolved"])


def test_confirmed_binding_content_change_breaks_reviewed_fingerprint(workspace_factory):
    roots = workspace_factory()
    design = roots["bdd_design"] / "ping.feature"
    design.write_text(_ping_design_feature(), encoding="utf-8")
    result = generate_bindings(roots["bdd_design"], roots["generated"] / "bindings")[0]
    document = load_yaml(result.path)
    binding = document["bindings"][0]
    candidate = binding["operation_candidates"][0]
    binding["operations"] = [{
        "sequence": 1,
        **{key: candidate[key] for key in ("source_id", "operation_id", "method", "path")},
        "case_id": candidate["suggested_case_id"],
    }]
    binding["review"] = {"confirmed_by": "tester", "confirmed_at": "2026-07-10", "notes": "approved"}
    _seal_binding_in_place(binding)
    dump_yaml(result.path, document)
    document["bindings"][0]["operations"][0]["assertions"] = [
        {"type": "status_code", "expected": 201}
    ]
    dump_yaml(result.path, document)

    with pytest.raises(ValueError, match="reviewed_fingerprint"):
        load_binding_documents(roots["generated"] / "bindings")


@pytest.mark.parametrize(
    "tags",
    ["@SCN-ONE @api", "@SCN-ONE @SCN-TWO @REQ-X @api"],
)
def test_binding_generation_enforces_scenario_and_requirement_tags(workspace_factory, tags):
    roots = workspace_factory()
    (roots["bdd_design"] / "invalid.feature").write_text(
        f"""# language: zh-CN
功能: 协议校验
  {tags}
  场景: 非法 tag
    当 调用接口
    那么 返回结果
""",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="设计态 Gherkin 协议校验失败"):
        generate_bindings(roots["bdd_design"], roots["generated"] / "bindings")


def test_confirmed_binding_requires_complete_iso_review(workspace_factory):
    roots = workspace_factory()
    binding_dir = roots["generated"] / "bindings"
    binding_dir.mkdir(parents=True)
    dump_yaml(
        binding_dir / "invalid.bindings.yaml",
        {
            "version": "2.0",
            "schema_version": "2.0",
            "framework_version": "2.0.0",
            "source_feature": "review.feature",
            "bindings": [
                {
                    "scenario": {
                        "scenario_id": "SCN-REVIEW-001",
                        "name": "review validation",
                        "source_file": "review.feature",
                    },
                    "automation_scope": "api",
                    "binding_status": "confirmed",
                    "operations": [
                        {
                            "sequence": 1,
                            "source_id": "review-api",
                            "operation_id": "reviewOperation",
                            "method": "GET",
                            "path": "/review",
                            "case_id": "api.review",
                        }
                    ],
                    "review": {"confirmed_by": "tester", "confirmed_at": "not-a-date", "notes": "checked"},
                }
            ],
        },
    )

    with pytest.raises(ValueError, match="ISO confirmed_at"):
        load_binding_documents(binding_dir)


def test_binding_v1_is_rejected_without_compatibility_migration(workspace_factory):
    roots = workspace_factory()
    binding_dir = roots["generated"] / "bindings"
    binding_dir.mkdir(parents=True)
    document = _minimal_confirmed_binding_document()
    document["version"] = "1.0"
    dump_yaml(binding_dir / "legacy.bindings.yaml", document)

    with pytest.raises(ValueError, match="仅支持 Binding 2.0"):
        load_binding_documents(binding_dir)


@pytest.mark.parametrize(
    ("missing_field", "message"),
    [
        ("sequence", "sequence"),
        ("source_id", "source_id"),
        ("method", "method"),
        ("path", "path"),
    ],
)
def test_confirmed_binding_rejects_missing_operation_identity(
    workspace_factory,
    missing_field,
    message,
):
    roots = workspace_factory()
    binding_dir = roots["generated"] / "bindings"
    binding_dir.mkdir(parents=True)
    document = _minimal_confirmed_binding_document()
    document["bindings"][0]["operations"][0].pop(missing_field)
    dump_yaml(binding_dir / "missing-operation-field.bindings.yaml", document)

    with pytest.raises(ValueError, match=message):
        load_binding_documents(binding_dir)


def test_confirmed_binding_compiles_in_operation_order_and_has_no_undefined_steps(workspace_factory):
    roots = workspace_factory()
    artifact = generate_from_openapi()[0]
    operation = load_yaml(artifact.case_path)["cases"][artifact.case_id]["openapi"]
    binding_dir = roots["generated"] / "bindings"
    feature_dir = roots["generated"] / "executable-features"
    binding_dir.mkdir(parents=True)
    dump_yaml(
        binding_dir / "ping.bindings.yaml",
        _seal_document({
            "version": "2.0",
            "schema_version": "2.0",
            "framework_version": "2.0.0",
            "source_feature": str(roots["bdd_design"] / "ping.feature"),
            "bindings": [
                {
                    "requirement": {"requirement_ids": ["REQ-PING"]},
                    "scenario": {
                        "scenario_id": "SCN-PING-001",
                        "name": "查询服务状态",
                        "source_file": "ping.feature",
                    },
                    "automation_scope": "api",
                    "binding_status": "confirmed",
                    "operation_candidates": [],
                    "operations": [
                        {
                            "sequence": 2,
                            **operation,
                            "case_id": "api.ping",
                            "assertions": [{"type": "jsonpath_equals", "jsonpath": "$.status", "expected": "ok"}],
                        },
                        {
                            "sequence": 1,
                            **operation,
                            "case_id": "api.ping",
                            "dataset_id": "api.ping.positive",
                            "assertions": [{"type": "status_code", "expected": 200}, {"type": "schema"}],
                            "extracts": [{"jsonpath": "$.status", "parameter": "service_status"}],
                        },
                    ],
                    "examples": [],
                    "review": {"confirmed_by": "tester", "confirmed_at": "2026-07-10", "notes": "approved"},
                    "unresolved": [],
                },
                {
                    "requirement": {"requirement_ids": ["REQ-UI"]},
                    "scenario": {
                        "scenario_id": "SCN-UI-001",
                        "name": "页面展示",
                        "source_file": "ping.feature",
                    },
                    "automation_scope": "e2e_pending",
                    "binding_status": "not_applicable",
                    "operation_candidates": [],
                    "operations": [],
                    "examples": [],
                    "review": {},
                    "unresolved": [],
                },
            ],
        }),
    )

    result = compile_bindings(binding_dir, feature_dir)
    text = result.feature_paths[0].read_text(encoding="utf-8")
    assert text.index('使用数据集 "api.ping.positive"') < text.index('当 执行接口用例 "api.ping"')
    assert "SCN-UI-001" not in text
    assert result.skipped == ["SCN-UI-001: e2e_pending"]

    install_behave_support(feature_dir)
    completed = subprocess.run(
        [sys.executable, "-m", "behave", str(feature_dir), "--dry-run"],
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "undefined" not in (completed.stdout + completed.stderr).lower()


def test_confirmed_outline_resolves_case_and_dataset_assets_per_example(workspace_factory):
    roots = workspace_factory()
    artifact = generate_from_openapi()[0]
    case_document = load_yaml(artifact.case_path)
    primary_case_id = artifact.case_id
    secondary_case_id = f"{primary_case_id}.secondary"
    case_document["cases"][secondary_case_id] = {
        **case_document["cases"][primary_case_id],
        "description": "secondary outline case",
    }
    dump_yaml(artifact.case_path, case_document)

    dataset_document = load_yaml(artifact.dataset_path)
    primary_dataset_id = artifact.dataset_ids[0]
    secondary_dataset_id = f"{secondary_case_id}.positive"
    dataset_document["datasets"][secondary_dataset_id] = {
        **dataset_document["datasets"][primary_dataset_id],
        "case_id": secondary_case_id,
        "title": "secondary outline dataset",
    }
    dump_yaml(artifact.dataset_path, dataset_document)

    case = case_document["cases"][primary_case_id]
    binding_dir = roots["generated"] / "bindings"
    binding_dir.mkdir(parents=True)
    dump_yaml(
        binding_dir / "outline.bindings.yaml",
        _seal_document({
            "version": "2.0",
            "schema_version": "2.0",
            "framework_version": "2.0.0",
            "source_feature": "outline.feature",
            "bindings": [
                {
                    "requirement": {"requirement_ids": ["REQ-OUTLINE"]},
                    "scenario": {
                        "scenario_id": "SCN-OUTLINE-001",
                        "name": "按示例选择接口资产",
                        "source_file": "outline.feature",
                        "kind": "outline",
                    },
                    "automation_scope": "api",
                    "binding_status": "confirmed",
                    "operations": [
                        {
                            "sequence": 1,
                            **case["openapi"],
                            "case_id": "<case_id>",
                            "dataset_id": "<dataset_id>",
                            "assertions": [{"type": "status_code", "expected": 200}],
                        }
                    ],
                    "examples": [
                        {"case_id": primary_case_id, "dataset_id": primary_dataset_id},
                        {"case_id": secondary_case_id, "dataset_id": secondary_dataset_id},
                    ],
                    "review": {
                        "confirmed_by": "tester",
                        "confirmed_at": "2026-07-13",
                        "notes": "parameterized assets reviewed",
                    },
                }
            ],
        }),
    )

    result = compile_bindings(binding_dir, roots["generated"] / "executable-features")

    text = result.feature_paths[0].read_text(encoding="utf-8")
    assert "场景: 按示例选择接口资产 [example 001]" in text
    assert "场景: 按示例选择接口资产 [example 002]" in text
    assert "@ATM-EXAMPLE-001" in text
    assert "@ATM-EXAMPLE-002" in text
    assert '执行接口用例 "<case_id>"' not in text
    assert primary_dataset_id in text
    assert secondary_dataset_id in text

    summary = roots["reports"] / "execution.yaml"
    dump_yaml(
        summary,
        {
            "executions": [
                {
                    "execution_id": "outline-primary",
                    "scenario_id": "SCN-OUTLINE-001",
                    "scenario_instance_id": "SCN-OUTLINE-001#example-001",
                    "example_index": 1,
                    "operation_sequence": 1,
                    "operation": case["openapi"],
                    "case_id": primary_case_id,
                    "dataset_id": primary_dataset_id,
                    "scenario_status": "passed",
                    "http_status_code": 200,
                },
                {
                    "execution_id": "outline-secondary",
                    "scenario_id": "SCN-OUTLINE-001",
                    "scenario_instance_id": "SCN-OUTLINE-001#example-002",
                    "example_index": 2,
                    "operation_sequence": 1,
                    "operation": case["openapi"],
                    "case_id": secondary_case_id,
                    "dataset_id": secondary_dataset_id,
                    "scenario_status": "failed",
                    "http_status_code": 503,
                },
            ]
        },
    )

    trace_rows = build_binding_trace_rows(binding_dir, summary)
    assert [
        (row["example_index"], row["case_id"], row["dataset_id"], row["execution_status"])
        for row in trace_rows
    ] == [
        (1, primary_case_id, primary_dataset_id, "passed"),
        (2, secondary_case_id, secondary_dataset_id, "failed"),
    ]
    coverage = write_coverage_summary(trace_rows, roots["reports"] / "coverage.md")
    text = coverage.read_text(encoding="utf-8")
    assert "| API/API-indirect 场景实例 | 2 |" in text
    assert "| 最终通过场景实例 | 1 |" in text
    assert "| 最终失败场景实例 | 1 |" in text


def test_report_final_status_is_mutually_exclusive_for_multi_operation_instance(tmp_path):
    rows = [
        {
            "scenario_id": "SCN-REPORT-001",
            "scenario_instance_id": "SCN-REPORT-001",
            "automation_scope": "api",
            "execution_status": "failed",
            "operation_id": "first",
            "source_id": "source",
            "method": "POST",
            "path": "/first",
            "match_confidence": "confirmed",
        },
        {
            "scenario_id": "SCN-REPORT-001",
            "scenario_instance_id": "SCN-REPORT-001",
            "automation_scope": "api",
            "execution_status": "not_run",
            "operation_id": "second",
            "source_id": "source",
            "method": "GET",
            "path": "/second",
            "match_confidence": "confirmed",
        },
    ]

    coverage = write_coverage_summary(rows, tmp_path / "coverage.md")
    matrix = write_trace_matrix_csv(rows, tmp_path / "matrix.csv")

    text = coverage.read_text(encoding="utf-8")
    assert "| 最终失败场景实例 | 1 |" in text
    assert "| 未执行场景实例 | 0 |" in text
    assert matrix.read_text(encoding="utf-8").count(",failed,") >= 2


def test_candidate_binding_blocks_strict_compilation(workspace_factory):
    roots = workspace_factory()
    binding_dir = roots["generated"] / "bindings"
    binding_dir.mkdir(parents=True)
    dump_yaml(
        binding_dir / "candidate.bindings.yaml",
        {
            "version": "2.0",
            "schema_version": "2.0",
            "framework_version": "2.0.0",
            "source_feature": "candidate.feature",
            "bindings": [
                {
                    "scenario": {
                        "scenario_id": "SCN-CANDIDATE",
                        "name": "candidate",
                        "source_file": "candidate.feature",
                    },
                    "automation_scope": "api",
                    "binding_status": "candidate",
                    "requirement": {"requirement_ids": ["REQ-CANDIDATE"]},
                    "operations": [],
                }
            ],
        },
    )

    with pytest.raises(BindingCompilationError, match="SCN-CANDIDATE"):
        compile_bindings(binding_dir, roots["generated"] / "executable-features", fail_on_unresolved=True)


@pytest.mark.parametrize(
    ("operation", "message"),
    [
        ({"operation_id": "missingOperation", "case_id": "api.ping"}, "不存在 OpenAPI operation"),
        ({"operation_id": "getPing", "case_id": "api.missing"}, "未找到接口用例"),
        (
            {"operation_id": "getPing", "case_id": "api.ping", "dataset_id": "api.ping.missing"},
            "未找到数据集",
        ),
    ],
)
def test_confirmed_binding_rejects_missing_runtime_assets(workspace_factory, operation, message):
    roots = workspace_factory()
    artifacts = generate_from_openapi()
    generated_case = load_yaml(artifacts[0].case_path)["cases"][artifacts[0].case_id]
    operation = {
        **generated_case["openapi"],
        **operation,
        "sequence": 1,
    }
    binding_dir = roots["generated"] / "bindings"
    binding_dir.mkdir(parents=True)
    dump_yaml(
        binding_dir / "invalid-assets.bindings.yaml",
        _seal_document({
            "version": "2.0",
            "schema_version": "2.0",
            "framework_version": "2.0.0",
            "source_feature": "invalid-assets.feature",
            "bindings": [
                {
                    "scenario": {
                        "scenario_id": "SCN-ASSET-001",
                        "name": "invalid asset",
                        "source_file": "invalid-assets.feature",
                    },
                    "automation_scope": "api",
                    "binding_status": "confirmed",
                    "operations": [operation],
                    "review": {
                        "confirmed_by": "tester",
                        "confirmed_at": "2026-07-10",
                        "notes": "approved",
                    },
                }
            ],
        }),
    )

    with pytest.raises(BindingCompilationError, match=message):
        compile_bindings(binding_dir, roots["generated"] / "executable-features")


def test_binding_quality_keeps_e2e_pending_out_of_api_result(workspace_factory):
    roots = workspace_factory()
    binding_dir = roots["generated"] / "bindings"
    binding_dir.mkdir(parents=True)
    dump_yaml(
        binding_dir / "ui.bindings.yaml",
        {
            "version": "2.0",
            "schema_version": "2.0",
            "framework_version": "2.0.0",
            "source_feature": "ui.feature",
            "bindings": [
                {
                    "requirement": {"requirement_ids": ["REQ-UI"]},
                    "scenario": {
                        "scenario_id": "SCN-UI",
                        "name": "页面展示",
                        "source_file": "ui.feature",
                    },
                    "automation_scope": "e2e_pending",
                    "binding_status": "not_applicable",
                    "operations": [],
                }
            ],
        },
    )

    row = build_binding_trace_rows(binding_dir, roots["reports"] / "missing.yaml")[0]

    assert row["execution_status"] == "e2e_pending"
    assert row["assertion_result"] == "不适用（待 E2E）"


def test_execution_trace_matches_scenario_id_not_display_name(workspace_factory):
    roots = workspace_factory()
    binding_dir = roots["generated"] / "bindings"
    binding_dir.mkdir(parents=True)
    dump_yaml(
        binding_dir / "trace.bindings.yaml",
        _seal_document({
            "version": "2.0",
            "schema_version": "2.0",
            "framework_version": "2.0.0",
            "source_feature": "trace.feature",
            "bindings": [
                {
                    "requirement": {"requirement_ids": ["REQ-TRACE"]},
                    "scenario": {
                        "scenario_id": "SCN-TRACE-001",
                        "name": "相同显示名称",
                        "source_file": "trace.feature",
                    },
                    "automation_scope": "api",
                    "binding_status": "confirmed",
                    "operations": [
                        {
                            "sequence": 1,
                            "source_id": "trace-api",
                            "operation_id": "getPing",
                            "method": "GET",
                            "path": "/ping",
                            "case_id": "api.ping",
                            "assertions": [{"type": "status_code", "expected": 200}],
                        }
                    ],
                    "review": {"confirmed_by": "tester", "confirmed_at": "2026-07-10", "notes": "approved"},
                }
            ],
        }),
    )
    summary = roots["reports"] / "execution.yaml"
    dump_yaml(
        summary,
        {
            "executions": [
                {
                    "scenario": "相同显示名称",
                    "scenario_id": "SCN-OTHER-001",
                    "case_id": "api.ping",
                    "scenario_status": "passed",
                    "http_status_code": 200,
                }
            ]
        },
    )

    row = build_binding_trace_rows(binding_dir, summary)[0]

    assert row["execution_status"] == "not_run"


def _ping_design_feature() -> str:
    return """# language: zh-CN
@api
功能: 服务状态
  @SCN-PING-001 @REQ-PING
  场景: 通过 getPing 查询服务状态接口
    当 调用 getPing 接口
    那么 响应状态码为200
"""


def _minimal_confirmed_binding_document() -> dict:
    return _seal_document({
        "version": "2.0",
        "schema_version": "2.0",
        "framework_version": "2.0.0",
        "source_feature": "strict.feature",
        "bindings": [
            {
                "requirement": {"requirement_ids": ["REQ-STRICT"]},
                "scenario": {
                    "scenario_id": "SCN-STRICT-001",
                    "name": "strict binding",
                    "source_file": "strict.feature",
                },
                "automation_scope": "api",
                "binding_status": "confirmed",
                "operations": [
                    {
                        "sequence": 1,
                        "source_id": "strict-api",
                        "operation_id": "strictOperation",
                        "method": "GET",
                        "path": "/strict",
                        "case_id": "api.strict",
                    }
                ],
                "review": {
                    "confirmed_by": "reviewer",
                    "confirmed_at": "2026-07-13",
                    "notes": "strict contract reviewed",
                },
            }
        ],
    })
