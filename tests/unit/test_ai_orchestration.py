from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from bdd_framework.application.pipeline import PipelineResult
from bdd_framework.config.workspace import WorkspaceConfigError, load_workspace_config
from bdd_framework.orchestration.models import GateStatus
from bdd_framework.orchestration.service import (
    approve_gate,
    initialize_orchestration,
    load_orchestration_state,
    prepare_execution_assets,
    record_failure_analysis,
    run_gated_pipeline,
)


def _reviewable_workspace(workspace_factory):
    roots = workspace_factory(
        inputs={
            "openapi": ["openapi"],
            "raw_requirements": ["requirements/raw"],
            "bdd_design": ["bdd-design"],
        }
    )
    raw_dir = roots["inputs"] / "requirements" / "raw"
    raw_dir.mkdir(parents=True)
    (raw_dir / "ping.md").write_text("调用 ping 接口时应返回成功。\n", encoding="utf-8")
    (roots["bdd_design"] / "ping.feature").write_text(
        """# language: zh-CN
@REQ-PING-001
功能: Ping 服务
  @SCN-PING-001 @api
  场景: 获取 Ping 状态
    当 客户端调用 getPing 接口
    那么 接口返回成功状态
""",
        encoding="utf-8",
    )
    return roots, load_workspace_config()


def _confirm_generated_binding(workspace) -> None:
    binding_path = next(workspace.binding_dir().rglob("*.bindings.yaml"))
    document = yaml.safe_load(binding_path.read_text(encoding="utf-8"))
    binding = document["bindings"][0]
    candidate = binding["operation_candidates"][0]
    binding["binding_status"] = "confirmed"
    binding["operations"] = [
        {
            "sequence": 1,
            "source_id": candidate["source_id"],
            "operation_id": candidate["operation_id"],
            "method": candidate["method"],
            "path": candidate["path"],
            "case_id": candidate["suggested_case_id"],
            "dataset_id": candidate["suggested_dataset_id"],
        }
    ]
    binding["review"] = {
        "confirmed_by": "tester",
        "confirmed_at": "2026-07-14T00:00:00Z",
        "notes": "已核对场景与 OpenAPI operation。",
    }
    binding["unresolved"] = []
    binding_path.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _approve_through_data(workspace):
    initialize_orchestration(workspace)
    approve_gate(workspace, "G1", reviewer="tester", note="需求规则和待确认项已完成评审")
    approve_gate(workspace, "G2", reviewer="tester", note="设计态 Gherkin 与覆盖矩阵已确认")
    prepare_execution_assets(workspace)
    _confirm_generated_binding(workspace)
    state = load_orchestration_state(workspace)
    assert state.gates["G3"].status == GateStatus.PASSED
    return approve_gate(workspace, "G4", reviewer="tester", note="数据来自 OpenAPI 显式响应和需求证据")


def test_orchestration_requires_human_approvals_and_locks_expectations(workspace_factory):
    _, workspace = _reviewable_workspace(workspace_factory)

    state = initialize_orchestration(workspace)

    assert state.gates["G0"].status == GateStatus.PASSED
    assert state.gates["G1"].status == GateStatus.PENDING
    with pytest.raises(WorkspaceConfigError, match="G1"):
        prepare_execution_assets(workspace)

    state = _approve_through_data(workspace)

    assert state.gates["G4"].status == GateStatus.APPROVED
    assert state.gates["G6"].status == GateStatus.NOT_APPLICABLE
    assert state.gates["G7"].status == GateStatus.PASSED


def test_expectation_change_invalidates_data_and_expectation_gates(workspace_factory):
    _, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    dataset_path = next(workspace.dataset_dir().rglob("*.yaml"))
    document = yaml.safe_load(dataset_path.read_text(encoding="utf-8"))
    dataset = next(iter(document["datasets"].values()))
    dataset["expected_status_code"] = 201
    dataset_path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")

    state = load_orchestration_state(workspace)

    assert state.gates["G4"].status == GateStatus.PENDING
    assert state.gates["G7"].status == GateStatus.PENDING
    assert "禁止静默修改业务预期" in state.gates["G7"].summary


def test_openapi_change_invalidates_prepared_binding_and_downstream_approvals(workspace_factory):
    roots, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    openapi_path = roots["openapi"] / "ping.openapi.yaml"
    openapi_path.write_text(
        openapi_path.read_text(encoding="utf-8") + "\n# interface revision\n",
        encoding="utf-8",
    )

    state = load_orchestration_state(workspace)

    assert state.gates["G3"].status == GateStatus.PENDING
    assert "重新生成并评审 Binding" in state.gates["G3"].summary
    assert state.gates["G4"].status == GateStatus.PENDING
    assert state.gates["G7"].status == GateStatus.PENDING


def test_gated_pipeline_records_failure_and_requires_analysis_before_retry(workspace_factory, monkeypatch):
    _, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)

    monkeypatch.setattr(
        "bdd_framework.orchestration.service.run_pipeline",
        lambda **kwargs: PipelineResult((), (), 1, None),
    )
    state, result = run_gated_pipeline(workspace)

    assert result.behave_exit_code == 1
    assert state.retry_analysis_required is True
    assert state.failure_iterations == 0
    with pytest.raises(WorkspaceConfigError, match="尚未记录根因"):
        run_gated_pipeline(workspace)

    state = record_failure_analysis(
        workspace,
        cause="测试环境未启动",
        action="启动已确认的测试环境，不修改业务预期",
    )
    assert state.retry_analysis_required is False
    assert state.failure_iterations == 1


def test_gated_pipeline_allows_two_controlled_corrections_after_initial_failure(
    workspace_factory,
    monkeypatch,
):
    _, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    monkeypatch.setattr(
        "bdd_framework.orchestration.service.run_pipeline",
        lambda **kwargs: PipelineResult((), (), 1, None),
    )

    state, _ = run_gated_pipeline(workspace)
    assert state.failure_iterations == 0
    assert state.gates["G8"].status == GateStatus.PASSED

    record_failure_analysis(workspace, cause="首次失败", action="执行第 1 轮受控修正")
    state, _ = run_gated_pipeline(workspace)
    assert state.failure_iterations == 1
    assert state.gates["G8"].status == GateStatus.PASSED

    record_failure_analysis(workspace, cause="重试仍失败", action="执行第 2 轮受控修正")
    state, _ = run_gated_pipeline(workspace)
    assert state.failure_iterations == 2
    assert state.gates["G8"].status == GateStatus.BLOCKED
    with pytest.raises(WorkspaceConfigError, match="达到上限"):
        record_failure_analysis(workspace, cause="再次失败", action="不应允许第 3 轮修正")


def test_gated_pipeline_marks_report_gate_after_success(workspace_factory, monkeypatch):
    _, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    report = workspace.quality_report_dir() / "summary.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("ok\n", encoding="utf-8")
    monkeypatch.setattr(
        "bdd_framework.orchestration.service.run_pipeline",
        lambda **kwargs: PipelineResult((Path("feature.feature"),), (report,), 0, None),
    )

    state, _ = run_gated_pipeline(workspace)

    assert state.gates["G5"].status == GateStatus.PASSED
    assert state.gates["G9"].status == GateStatus.PASSED
