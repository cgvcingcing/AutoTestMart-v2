from __future__ import annotations

from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

from bdd_framework.assertion_classifier import E2E_PENDING_SCOPE, UNRESOLVED_SCOPE, classify_scenario
from bdd_framework.binding_quality import build_binding_trace_rows
from bdd_framework.feature_compiler import BindingCompilationError, compile_bindings
from bdd_framework.openapi_index import build_operation_index
from bdd_framework.scenario_binding import generate_bindings
from bdd_framework.scenario_parser import parse_feature_file
from bdd_framework.workspace_config import configure_workspace
from bdd_framework.yaml_utils import dump_yaml, load_yaml


PROJECT_ROOT = Path(__file__).resolve().parents[2]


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
    classification = classify_scenario(scenario)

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

    classification = classify_scenario(parse_feature_file(feature)[0])

    assert classification.scope == E2E_PENDING_SCOPE


def test_binding_generation_preserves_confirmed_review(tmp_path, monkeypatch):
    roots = _configure_temp_workspace(tmp_path, monkeypatch)
    design_dir = roots["generated"] / "bdd-design"
    binding_dir = roots["generated"] / "bindings"
    design_dir.mkdir(parents=True)
    (design_dir / "ping.feature").write_text(_ping_design_feature(), encoding="utf-8")

    operations = build_operation_index(roots["inputs"] / "openapi")
    result = generate_bindings(design_dir, binding_dir, operations)[0]
    document = load_yaml(result.path)
    binding = document["bindings"][0]
    assert binding["binding_status"] == "candidate"
    assert binding["operation_candidates"][0]["operation_id"] == "getPing"

    binding["binding_status"] = "confirmed"
    binding["operations"] = [
        {
            "sequence": 1,
            "operation_id": "getPing",
            "case_id": "api.ping",
            "dataset_id": "api.ping.positive",
            "assertions": [{"type": "status_code", "expected": 200}, {"type": "schema"}],
        }
    ]
    binding["review"] = {"confirmed_by": "tester", "confirmed_at": "2026-07-10", "notes": "approved"}
    dump_yaml(result.path, document)

    generate_bindings(design_dir, binding_dir, operations)
    refreshed = load_yaml(result.path)["bindings"][0]
    assert refreshed["binding_status"] == "confirmed"
    assert refreshed["operations"][0]["case_id"] == "api.ping"
    assert refreshed["review"]["confirmed_by"] == "tester"


def test_confirmed_binding_compiles_in_operation_order_and_has_no_undefined_steps(tmp_path, monkeypatch):
    roots = _configure_temp_workspace(tmp_path, monkeypatch)
    binding_dir = roots["generated"] / "bindings"
    feature_dir = roots["generated"] / "executable-features"
    binding_dir.mkdir(parents=True)
    dump_yaml(
        binding_dir / "ping.bindings.yaml",
        {
            "version": "1.0",
            "source_feature": str(roots["generated"] / "bdd-design" / "ping.feature"),
            "bindings": [
                {
                    "requirement": {"requirement_ids": ["REQ-PING"]},
                    "scenario": {"scenario_id": "SCN-PING-001", "name": "查询服务状态"},
                    "automation_scope": "api",
                    "binding_status": "confirmed",
                    "operation_candidates": [],
                    "operations": [
                        {
                            "sequence": 2,
                            "case_id": "api.ping",
                            "assertions": [{"type": "jsonpath_equals", "jsonpath": "$.status", "expected": "ok"}],
                        },
                        {
                            "sequence": 1,
                            "case_id": "api.ping",
                            "dataset_id": "api.ping.positive",
                            "assertions": [{"type": "status_code", "expected": 200}, {"type": "schema"}],
                            "extracts": [{"jsonpath": "$.status", "parameter": "service_status"}],
                        },
                    ],
                    "examples": [],
                    "review": {},
                    "unresolved": [],
                },
                {
                    "requirement": {"requirement_ids": ["REQ-UI"]},
                    "scenario": {"scenario_id": "SCN-UI-001", "name": "页面展示"},
                    "automation_scope": "e2e_pending",
                    "binding_status": "not_applicable",
                    "operation_candidates": [],
                    "operations": [],
                    "examples": [],
                    "review": {},
                    "unresolved": [],
                },
            ],
        },
    )

    result = compile_bindings(binding_dir, feature_dir)
    text = result.feature_paths[0].read_text(encoding="utf-8")
    assert text.index('使用数据集 "api.ping.positive"') < text.index('当 执行接口用例 "api.ping"')
    assert "SCN-UI-001" not in text
    assert result.skipped == ["SCN-UI-001: e2e_pending"]

    shutil.copy2(PROJECT_ROOT / "features" / "environment.py", feature_dir / "environment.py")
    shutil.copytree(PROJECT_ROOT / "features" / "steps", feature_dir / "steps")
    completed = subprocess.run(
        [str(PROJECT_ROOT / "venv" / "bin" / "behave"), str(feature_dir), "--dry-run"],
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "undefined" not in (completed.stdout + completed.stderr).lower()


def test_candidate_binding_blocks_strict_compilation(tmp_path, monkeypatch):
    roots = _configure_temp_workspace(tmp_path, monkeypatch)
    binding_dir = roots["generated"] / "bindings"
    binding_dir.mkdir(parents=True)
    dump_yaml(
        binding_dir / "candidate.bindings.yaml",
        {
            "version": "1.0",
            "source_feature": "candidate.feature",
            "bindings": [
                {
                    "scenario": {"scenario_id": "SCN-CANDIDATE", "name": "candidate"},
                    "automation_scope": "api",
                    "binding_status": "candidate",
                    "operations": [],
                }
            ],
        },
    )

    with pytest.raises(BindingCompilationError, match="SCN-CANDIDATE"):
        compile_bindings(binding_dir, roots["generated"] / "executable-features", fail_on_unresolved=True)


def test_binding_quality_keeps_e2e_pending_out_of_api_result(tmp_path, monkeypatch):
    roots = _configure_temp_workspace(tmp_path, monkeypatch)
    binding_dir = roots["generated"] / "bindings"
    binding_dir.mkdir(parents=True)
    dump_yaml(
        binding_dir / "ui.bindings.yaml",
        {
            "version": "1.0",
            "source_feature": "ui.feature",
            "bindings": [
                {
                    "requirement": {"requirement_ids": ["REQ-UI"]},
                    "scenario": {"scenario_id": "SCN-UI", "name": "页面展示"},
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


def _configure_temp_workspace(tmp_path: Path, monkeypatch) -> dict[str, Path]:
    workspace = tmp_path / "workspace"
    roots = {
        "inputs": workspace / "inputs",
        "generated": workspace / "generated",
        "runtime": workspace / "runtime",
        "reports": workspace / "reports",
    }
    openapi_dir = roots["inputs"] / "openapi"
    openapi_dir.mkdir(parents=True)
    shutil.copy2(
        PROJECT_ROOT / "tests" / "fixtures" / "external_workspace" / "inputs" / "openapi" / "ping.openapi.yaml",
        openapi_dir / "ping.openapi.yaml",
    )
    config_path = workspace / "ai-bdd.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "version": "1.0",
                "workspace": {
                    "input_root": str(roots["inputs"]),
                    "generated_root": str(roots["generated"]),
                    "runtime_root": str(roots["runtime"]),
                    "report_root": str(roots["reports"]),
                },
                "inputs": {"openapi": ["openapi"]},
                "outputs": {
                    "bdd_design": "bdd-design",
                    "bindings": "bindings",
                    "executable_features": "executable-features",
                    "cases": "cases",
                    "datasets": "datasets",
                },
                "environment": {"base_url": "http://127.0.0.1:9", "headers": {}},
                "behavior": {"allow_project_fallback": False, "fail_on_unresolved_binding": True},
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("AI_BDD_CONFIG", str(config_path))
    configure_workspace(config_path)
    return roots


def _ping_design_feature() -> str:
    return """# language: zh-CN
@api
功能: 服务状态
  @SCN-PING-001 @REQ-PING
  场景: 通过 getPing 查询服务状态接口
    当 调用 getPing 接口
    那么 响应状态码为200
"""
