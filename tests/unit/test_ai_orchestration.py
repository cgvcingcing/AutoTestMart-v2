from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from click.testing import CliRunner

from bdd_framework.application.pipeline import PipelineResult, PipelineStageError
from bdd_framework.application.pipeline import run_pipeline as run_application_pipeline
from bdd_framework.binding.repository import approve_binding
from bdd_framework.domain import ArtifactNames, LatestRunManifest
from bdd_framework.cli import main
from bdd_framework.config.workspace import WorkspaceConfigError, load_workspace_config
from bdd_framework.orchestration.models import GateStatus
from bdd_framework.orchestration import service as orchestration_service
from bdd_framework.orchestration.service import (
    approve_execution,
    approve_gate,
    initialize_orchestration,
    load_orchestration_state,
    refresh_orchestration_state,
    prepare_execution_assets,
    record_failure_analysis,
    run_gated_pipeline,
)


def _reviewable_workspace(workspace_factory, *, generated_data: bool = False):
    inputs = {
        "openapi": ["openapi"],
        "raw_requirements": ["requirements/raw"],
        "bdd_design": ["bdd-design"],
    }
    if generated_data:
        inputs["generated_data"] = ["generated-data"]
    roots = workspace_factory(inputs=inputs)
    raw_dir = roots["inputs"] / "requirements" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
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
    if generated_data:
        recipes_dir = roots["inputs"] / "generated-data" / "recipes"
        recipes_dir.mkdir(parents=True, exist_ok=True)
        (recipes_dir / "orders.spec.yaml").write_text(
            "name: orders\nseed: 7\ntables: {}\n", encoding="utf-8"
        )
    return roots, load_workspace_config()


def _confirm_generated_binding(workspace) -> None:
    binding_path = next(workspace.binding_dir().rglob("*.bindings.yaml"))
    document = yaml.safe_load(binding_path.read_text(encoding="utf-8"))
    binding = document["bindings"][0]
    candidate = binding["operation_candidates"][0]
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
    binding["unresolved"] = []
    binding_path.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    approve_binding(
        workspace.binding_dir(),
        binding["scenario"]["scenario_id"],
        reviewer="tester",
        note="已核对场景与 OpenAPI operation。",
    )


def _approve_through_data(workspace):
    initialize_orchestration(workspace)
    approve_gate(workspace, "G1", reviewer="tester", note="需求规则和待确认项已完成评审")
    approve_gate(workspace, "G2", reviewer="tester", note="设计态 Gherkin 与覆盖矩阵已确认")
    prepare_execution_assets(workspace)
    _confirm_generated_binding(workspace)
    state = refresh_orchestration_state(workspace)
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


def test_refresh_loads_binding_documents_once(workspace_factory, monkeypatch):
    _, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    import bdd_framework.orchestration.refresh as orchestration_refresh
    original = orchestration_refresh.load_binding_documents
    calls = []

    def tracked_load(binding_dir):
        calls.append(binding_dir)
        return original(binding_dir)

    monkeypatch.setattr(orchestration_refresh, "load_binding_documents", tracked_load)

    refresh_orchestration_state(workspace)

    assert calls == [workspace.binding_dir()]


def test_prepare_builds_openapi_index_once(workspace_factory, monkeypatch):
    _, workspace = _reviewable_workspace(workspace_factory)
    initialize_orchestration(workspace)
    approve_gate(workspace, "G1", reviewer="tester", note="需求已确认")
    approve_gate(workspace, "G2", reviewer="tester", note="设计已确认")
    original = orchestration_service.build_operation_index
    calls = []

    def tracked_build(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(orchestration_service, "build_operation_index", tracked_build)

    prepare_execution_assets(workspace)

    assert calls == [True]


def test_g6_requires_approval_for_mutating_http_operation(workspace_factory):
    roots, workspace = _reviewable_workspace(workspace_factory)
    openapi_path = next(roots["openapi"].glob("*.yaml"))
    openapi_path.write_text(
        openapi_path.read_text(encoding="utf-8").replace("    get:\n", "    post:\n"),
        encoding="utf-8",
    )

    state = _approve_through_data(workspace)

    assert state.gates["G6"].status == GateStatus.PENDING
    state = approve_gate(workspace, "G6", reviewer="tester", note="允许调用写接口")
    assert state.gates["G6"].status == GateStatus.APPROVED


def test_g6_requires_approval_for_database_permissions_without_exposing_password(workspace_factory):
    roots, _ = _reviewable_workspace(workspace_factory)
    config = yaml.safe_load(roots["config"].read_text(encoding="utf-8"))
    config["databases"] = {
        "marketing": {
            "url": "jdbc:mysql://db.test:3306/",
            "username": "tester",
            "password": "database-secret",
            "access": {
                "marketing_system_manage": {
                    "tables": ["*"],
                    "permissions": ["select", "insert", "update", "delete"],
                }
            },
        }
    }
    roots["config"].write_text(
        yaml.safe_dump(config, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    workspace = load_workspace_config()

    state = initialize_orchestration(workspace)

    assert state.gates["G6"].status == GateStatus.PENDING
    assert "database:marketing:marketing_system_manage" in state.gates["G6"].summary
    assert "database-secret" not in str(state.model_dump(mode="json"))


def test_g4_requires_structured_evidence_for_resolved_fields(workspace_factory):
    _, workspace = _reviewable_workspace(workspace_factory)
    initialize_orchestration(workspace)
    approve_gate(workspace, "G1", reviewer="tester", note="需求已确认")
    approve_gate(workspace, "G2", reviewer="tester", note="设计已确认")
    prepare_execution_assets(workspace)
    _confirm_generated_binding(workspace)
    dataset_path = next(workspace.dataset_dir().rglob("*.yaml"))
    document = yaml.safe_load(dataset_path.read_text(encoding="utf-8"))
    dataset = next(iter(document["datasets"].values()))
    dataset["unresolved_fields"] = []
    dataset["evidence_required_fields"] = ["values.tenantId"]
    dataset["evidence"] = []
    dataset_path.write_text(yaml.safe_dump(document, allow_unicode=True, sort_keys=False), encoding="utf-8")
    refresh_orchestration_state(workspace)

    with pytest.raises(WorkspaceConfigError, match="缺少字段证据"):
        approve_gate(workspace, "G4", reviewer="tester", note="缺少证据")

    dataset["evidence"] = [{
        "field": "values.tenantId",
        "source_type": "user_confirmation",
        "source_ref": "review-20260717",
        "note": "测试人员确认",
    }]
    dataset_path.write_text(yaml.safe_dump(document, allow_unicode=True, sort_keys=False), encoding="utf-8")
    state = approve_gate(workspace, "G4", reviewer="tester", note="证据已补齐")
    assert state.gates["G4"].status == GateStatus.APPROVED


def _dataset_with_generated_evidence(workspace_factory, *, generated_data: bool, source_ref: str):
    _, workspace = _reviewable_workspace(workspace_factory, generated_data=generated_data)
    initialize_orchestration(workspace)
    approve_gate(workspace, "G1", reviewer="tester", note="需求已确认")
    approve_gate(workspace, "G2", reviewer="tester", note="设计已确认")
    prepare_execution_assets(workspace)
    _confirm_generated_binding(workspace)
    dataset_path = next(workspace.dataset_dir().rglob("*.yaml"))
    document = yaml.safe_load(dataset_path.read_text(encoding="utf-8"))
    dataset = next(iter(document["datasets"].values()))
    dataset["unresolved_fields"] = []
    dataset["evidence_required_fields"] = ["values.productId"]
    dataset["evidence"] = [{
        "field": "values.productId",
        "source_type": "generated_data",
        "source_ref": source_ref,
        "note": "受控造数：配方已经测试人员评审",
    }]
    dataset_path.write_text(yaml.safe_dump(document, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return workspace, dataset_path


def test_g4_accepts_generated_data_evidence_pointing_to_real_recipe(workspace_factory):
    workspace, _ = _dataset_with_generated_evidence(
        workspace_factory,
        generated_data=True,
        source_ref="generated-data/recipes/orders.spec.yaml#column=product_id",
    )

    state = approve_gate(workspace, "G4", reviewer="tester", note="generated_data 证据已核对")

    assert state.gates["G4"].status == GateStatus.APPROVED


@pytest.mark.parametrize(
    "generated_data, source_ref, message",
    [
        (True, "generated-data/recipes/missing.spec.yaml#column=product_id", "来源不存在"),
        (True, "openapi/ping.openapi.yaml#column=product_id", "不在受控造数目录内"),
        (False, "generated-data/recipes/orders.spec.yaml#column=product_id", "未配置 inputs.generated_data"),
    ],
)
def test_g4_blocks_generated_data_evidence_with_unverifiable_source(
    workspace_factory, generated_data, source_ref, message
):
    workspace, _ = _dataset_with_generated_evidence(
        workspace_factory, generated_data=generated_data, source_ref=source_ref
    )

    with pytest.raises(WorkspaceConfigError, match=message):
        approve_gate(workspace, "G4", reviewer="tester", note="来源不可核实")


def test_generated_data_change_invalidates_g4(workspace_factory):
    _, workspace = _reviewable_workspace(workspace_factory, generated_data=True)

    state = _approve_through_data(workspace)
    assert state.gates["G4"].status == GateStatus.APPROVED

    recipe = workspace.generated_data_inputs()[0] / "recipes" / "orders.spec.yaml"
    recipe.write_text("name: orders\nseed: 9\ntables: {}\n", encoding="utf-8")
    state = refresh_orchestration_state(workspace)

    assert state.gates["G4"].status == GateStatus.PENDING
    assert state.gates["G5"].status == GateStatus.PENDING


def test_g4_data_readiness_expands_outline_dataset_placeholders(workspace_factory):
    _, workspace = _reviewable_workspace(workspace_factory)
    initialize_orchestration(workspace)
    approve_gate(workspace, "G1", reviewer="tester", note="需求已确认")
    approve_gate(workspace, "G2", reviewer="tester", note="设计已确认")
    prepare_execution_assets(workspace)

    binding_path = next(workspace.binding_dir().rglob("*.bindings.yaml"))
    document = yaml.safe_load(binding_path.read_text(encoding="utf-8"))
    binding = document["bindings"][0]
    candidate = binding["operation_candidates"][0]
    base_dataset_id = candidate["suggested_dataset_id"]
    binding["operations"] = [
        {
            "sequence": 1,
            "source_id": candidate["source_id"],
            "operation_id": candidate["operation_id"],
            "method": candidate["method"],
            "path": candidate["path"],
            "case_id": candidate["suggested_case_id"],
            "dataset_id": base_dataset_id + ".<datasetKey>",
        }
    ]
    binding["examples"] = [{"datasetKey": "r01"}, {"datasetKey": "r02"}]
    binding["unresolved"] = []
    binding_path.write_text(yaml.safe_dump(document, allow_unicode=True, sort_keys=False), encoding="utf-8")
    approve_binding(
        workspace.binding_dir(),
        binding["scenario"]["scenario_id"],
        reviewer="tester",
        note="已核对 Outline Dataset 展开规则。",
    )

    dataset_path = next(workspace.dataset_dir().rglob("*.yaml"))
    dataset_document = yaml.safe_load(dataset_path.read_text(encoding="utf-8"))
    base_dataset = dataset_document["datasets"][base_dataset_id]
    dataset_document["datasets"][base_dataset_id + ".r01"] = dict(base_dataset)
    dataset_document["datasets"][base_dataset_id + ".r02"] = dict(base_dataset)
    dataset_path.write_text(
        yaml.safe_dump(dataset_document, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    state = refresh_orchestration_state(workspace)
    assert state.gates["G3"].status == GateStatus.PASSED
    state = approve_gate(workspace, "G4", reviewer="tester", note="Outline 数据已逐行确认")

    assert state.gates["G4"].status == GateStatus.APPROVED


def test_expectation_change_invalidates_data_and_expectation_gates(workspace_factory):
    _, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    dataset_path = next(workspace.dataset_dir().rglob("*.yaml"))
    document = yaml.safe_load(dataset_path.read_text(encoding="utf-8"))
    dataset = next(iter(document["datasets"].values()))
    dataset["expected_status_code"] = 201
    dataset_path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")

    state = refresh_orchestration_state(workspace)

    assert state.gates["G4"].status == GateStatus.PENDING
    assert state.gates["G7"].status == GateStatus.PENDING
    assert "禁止静默修改业务预期" in state.gates["G7"].summary


def test_openapi_change_requires_binding_reapproval_after_reprepare(workspace_factory):
    roots, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    openapi_path = roots["openapi"] / "ping.openapi.yaml"
    original = openapi_path.read_text(encoding="utf-8")
    revised = original.replace(
        "                    type: string\n",
        "                    type: string\n                    maxLength: 32\n",
        1,
    )
    assert revised != original
    openapi_path.write_text(
        revised,
        encoding="utf-8",
    )

    state = refresh_orchestration_state(workspace)

    assert state.gates["G3"].status == GateStatus.PENDING
    assert "重新生成并评审 Binding" in state.gates["G3"].summary
    assert state.gates["G4"].status == GateStatus.PENDING
    assert state.gates["G7"].status == GateStatus.PENDING

    state = prepare_execution_assets(workspace)
    binding = yaml.safe_load(
        next(workspace.binding_dir().rglob("*.bindings.yaml")).read_text(encoding="utf-8")
    )["bindings"][0]

    assert state.gates["G3"].status == GateStatus.PENDING
    assert binding["binding_status"] == "candidate"
    assert not binding["review"].get("reviewed_fingerprint")


def test_reapproving_binding_invalidates_downstream_human_gates(workspace_factory):
    roots, workspace = _reviewable_workspace(workspace_factory)
    openapi_path = next(roots["openapi"].glob("*.yaml"))
    openapi_path.write_text(
        openapi_path.read_text(encoding="utf-8").replace("    get:\n", "    post:\n"),
        encoding="utf-8",
    )
    _approve_through_data(workspace)
    state = approve_gate(workspace, "G6", reviewer="tester", note="允许调用写接口")
    assert state.gates["G4"].status == GateStatus.APPROVED
    assert state.gates["G6"].status == GateStatus.APPROVED

    state_path = workspace.orchestration_dir() / "state.yaml"
    state_document = yaml.safe_load(state_path.read_text(encoding="utf-8"))
    state_document["gates"]["G9"]["status"] = "passed"
    state_path.write_text(
        yaml.safe_dump(state_document, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    approve_binding(
        workspace.binding_dir(),
        "SCN-PING-001",
        reviewer="second-reviewer",
        note="重新核对受评审内容。",
    )

    state = refresh_orchestration_state(workspace)

    assert state.gates["G4"].status == GateStatus.PENDING
    assert state.gates["G6"].status == GateStatus.PENDING
    assert state.gates["G9"].status == GateStatus.PENDING
    assert state.history[-1].event == "binding_review_invalidated"


def test_status_load_is_read_only_and_does_not_require_secret_expansion(
    workspace_factory,
    monkeypatch,
):
    roots, workspace = _reviewable_workspace(workspace_factory)
    initialized = initialize_orchestration(workspace)
    path = workspace.orchestration_dir() / "state.yaml"
    before = path.read_bytes()

    config_document = yaml.safe_load(roots["config"].read_text(encoding="utf-8"))
    config_document["environment"]["headers"] = {"Authorization": "Bearer ${MISSING_STATUS_TOKEN}"}
    roots["config"].write_text(
        yaml.safe_dump(config_document, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    monkeypatch.delenv("MISSING_STATUS_TOKEN", raising=False)
    read_only_workspace = load_workspace_config(read_only=True)

    loaded = load_orchestration_state(read_only_workspace)

    assert loaded.session_id == initialized.session_id
    assert path.read_bytes() == before


def test_cli_status_before_init_returns_controlled_error(workspace_factory):
    roots = workspace_factory()

    result = CliRunner().invoke(
        main,
        ["--config", str(roots["config"]), "ai", "status", "--json-output"],
    )

    assert result.exit_code == 1
    assert "请先执行 ai init" in result.output
    assert "Traceback" not in result.output


def test_ai_pipeline_exit_code_reflects_g9_and_preserves_behave_failure(
    workspace_factory,
    monkeypatch,
):
    roots, workspace = _reviewable_workspace(workspace_factory)
    state = initialize_orchestration(workspace)
    state.gates["G9"].status = GateStatus.BLOCKED
    state.gates["G9"].summary = "报告证据不完整"

    monkeypatch.setattr(
        "bdd_framework.cli.run_gated_pipeline",
        lambda *args, **kwargs: (state, PipelineResult((), (), 0, None)),
    )
    blocked = CliRunner().invoke(
        main,
        ["--config", str(roots["config"]), "ai", "pipeline"],
    )

    assert blocked.exit_code == 1
    assert "G9 未通过" in blocked.output

    monkeypatch.setattr(
        "bdd_framework.cli.run_gated_pipeline",
        lambda *args, **kwargs: (state, PipelineResult((), (), 7, None)),
    )
    execution_failed = CliRunner().invoke(
        main,
        ["--config", str(roots["config"]), "ai", "pipeline"],
    )

    assert execution_failed.exit_code == 7


def test_gated_pipeline_records_failure_and_requires_analysis_before_retry(workspace_factory, monkeypatch):
    _, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    approve_execution(workspace, reviewer="tester", note="确认在测试环境执行当前全部场景")

    monkeypatch.setattr(
        "bdd_framework.orchestration.service.run_pipeline",
        lambda **kwargs: PipelineResult((), (), 1, None, "run-failed"),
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
    approve_execution(workspace, reviewer="tester", note="确认执行第 1 轮受控重试")


def test_execution_approval_is_single_use(workspace_factory, monkeypatch):
    _, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    approve_execution(workspace, reviewer="tester", note="确认在测试环境执行当前全部场景")
    monkeypatch.setattr(
        "bdd_framework.orchestration.service.run_pipeline",
        lambda **kwargs: PipelineResult((), (), 0, None),
    )

    run_gated_pipeline(workspace)

    with pytest.raises(WorkspaceConfigError, match="尚未取得用户确认"):
        run_gated_pipeline(workspace)


def test_execution_approval_is_bound_to_tags_and_allure(workspace_factory, monkeypatch):
    _, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    approve_execution(
        workspace,
        reviewer="tester",
        note="确认执行 smoke 范围并生成 Allure 结果",
        tags="@smoke",
        allure=True,
    )
    monkeypatch.setattr(
        "bdd_framework.orchestration.service.run_pipeline",
        lambda **kwargs: PipelineResult((), (), 0, None),
    )

    with pytest.raises(WorkspaceConfigError, match="执行范围已变化"):
        run_gated_pipeline(workspace, tags="@regression", allure=True)

    assert load_orchestration_state(workspace).execution_approval is None


def test_execution_approval_is_invalidated_by_workspace_identity_change(workspace_factory):
    roots, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    approve_execution(workspace, reviewer="tester", note="确认当前项目和需求")
    document = yaml.safe_load(roots["config"].read_text(encoding="utf-8"))
    document["workspace"]["requirement_name"] = "调整后的需求名称"
    roots["config"].write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    state = refresh_orchestration_state(load_workspace_config())

    assert state.execution_approval is None


def test_dry_run_failure_blocks_g5_without_starting_failure_iteration(workspace_factory, monkeypatch):
    _, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    approve_execution(workspace, reviewer="tester", note="确认执行当前全部场景")

    def fail_dry_run(**kwargs):
        raise PipelineStageError("dry-run", RuntimeError("step undefined"))

    monkeypatch.setattr("bdd_framework.orchestration.service.run_pipeline", fail_dry_run)

    with pytest.raises(PipelineStageError, match="dry-run"):
        run_gated_pipeline(workspace)

    state = load_orchestration_state(workspace)
    assert state.gates["G5"].status == GateStatus.BLOCKED
    assert state.gates["G9"].status == GateStatus.BLOCKED
    assert state.last_run_id == ""
    assert state.retry_analysis_required is False


def test_reporting_failure_keeps_g5_passed_and_requires_failure_analysis(
    workspace_factory,
    monkeypatch,
):
    _, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    approve_execution(workspace, reviewer="tester", note="确认执行当前全部场景")

    def fail_reporting(**kwargs):
        raise PipelineStageError("reporting", RuntimeError("performance evidence write failed"))

    monkeypatch.setattr("bdd_framework.orchestration.service.run_pipeline", fail_reporting)

    with pytest.raises(PipelineStageError, match="reporting"):
        run_gated_pipeline(workspace)

    state = load_orchestration_state(workspace)
    assert state.gates["G5"].status == GateStatus.PASSED
    assert state.gates["G9"].status == GateStatus.BLOCKED
    assert state.retry_analysis_required is True


def test_release_environment_cannot_be_approved_or_executed(workspace_factory):
    roots, _ = _reviewable_workspace(workspace_factory)
    document = yaml.safe_load(roots["config"].read_text(encoding="utf-8"))
    document["environment"]["kind"] = "release"
    roots["config"].write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    workspace = load_workspace_config()
    _approve_through_data(workspace)

    with pytest.raises(WorkspaceConfigError, match="生产环境"):
        approve_execution(workspace, reviewer="tester", note="不应允许")


def test_environment_change_invalidates_data_side_effect_and_execution_approval(workspace_factory):
    roots, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    document = yaml.safe_load(roots["config"].read_text(encoding="utf-8"))
    document["environment"]["name"] = "test-b"
    document["environment"]["base_url"] = "https://test-b.example.test"
    roots["config"].write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")

    state = refresh_orchestration_state(load_workspace_config())

    assert state.gates["G1"].status == GateStatus.APPROVED
    assert state.gates["G2"].status == GateStatus.APPROVED
    assert state.gates["G3"].status == GateStatus.PASSED
    assert state.gates["G4"].status == GateStatus.PENDING
    assert state.gates["G6"].status in {GateStatus.PENDING, GateStatus.NOT_APPLICABLE}
    assert state.execution_approval is None


def test_gated_pipeline_allows_two_controlled_corrections_after_initial_failure(
    workspace_factory,
    monkeypatch,
):
    _, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    approve_execution(workspace, reviewer="tester", note="确认在测试环境执行当前全部场景")
    monkeypatch.setattr(
        "bdd_framework.orchestration.service.run_pipeline",
        lambda **kwargs: PipelineResult((), (), 1, None, "run-failed"),
    )

    state, _ = run_gated_pipeline(workspace)
    assert state.failure_iterations == 0
    assert state.gates["G8"].status == GateStatus.PASSED

    record_failure_analysis(workspace, cause="首次失败", action="执行第 1 轮受控修正")
    approve_execution(workspace, reviewer="tester", note="确认执行第 1 轮受控重试")
    state, _ = run_gated_pipeline(workspace)
    assert state.failure_iterations == 1
    assert state.gates["G8"].status == GateStatus.PASSED

    record_failure_analysis(workspace, cause="重试仍失败", action="执行第 2 轮受控修正")
    approve_execution(workspace, reviewer="tester", note="确认执行第 2 轮受控重试")
    state, _ = run_gated_pipeline(workspace)
    assert state.failure_iterations == 2
    assert state.gates["G8"].status == GateStatus.BLOCKED
    with pytest.raises(WorkspaceConfigError, match="达到上限"):
        record_failure_analysis(workspace, cause="再次失败", action="不应允许第 3 轮修正")


def test_g9_blocks_empty_execution_and_non_isolated_report(workspace_factory, monkeypatch):
    _, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    approve_execution(workspace, reviewer="tester", note="确认在测试环境执行当前全部场景")
    report = workspace.quality_report_dir() / "summary.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("ok\n", encoding="utf-8")
    summary = workspace.runtime_root / "runs" / "run-test" / "behave_execution_summary.yaml"
    summary.parent.mkdir(parents=True, exist_ok=True)
    summary.write_text(
        yaml.safe_dump({
            "schema_version": "2.0",
            "framework_version": "2.0.0",
            "run_id": "run-test",
            "project_name": workspace.model.workspace.project_name,
            "requirement_name": workspace.model.workspace.requirement_name,
            "environment": {"name": "test", "kind": "test", "base_url": "http://127.0.0.1:9"},
            "executions": [],
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "bdd_framework.orchestration.service.run_pipeline",
        lambda **kwargs: PipelineResult(
            (Path("feature.feature"),),
            (report,),
            0,
            None,
            "run-test",
            summary,
        ),
    )

    state, _ = run_gated_pipeline(workspace)

    assert state.gates["G5"].status == GateStatus.PASSED
    assert state.gates["G9"].status == GateStatus.BLOCKED
    assert "契约无效" in state.gates["G9"].summary or "没有任何" in state.gates["G9"].summary


def test_g9_blocks_unredacted_execution_evidence(workspace_factory, monkeypatch):
    _, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    approve_execution(workspace, reviewer="tester", note="确认在测试环境执行当前全部场景")
    report = workspace.run_quality_report_dir("run-sensitive") / "summary.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("generated\n", encoding="utf-8")
    summary = workspace.run_evidence_dir("run-sensitive") / "behave_execution_summary.yaml"
    summary.parent.mkdir(parents=True, exist_ok=True)
    binding = yaml.safe_load(next(workspace.binding_dir().rglob("*.bindings.yaml")).read_text(encoding="utf-8"))["bindings"][0]
    operation = binding["operations"][0]
    summary.write_text(
        yaml.safe_dump({
            "schema_version": "2.0",
            "framework_version": "2.0.0",
            "run_id": "run-sensitive",
            "project_name": workspace.model.workspace.project_name,
            "requirement_name": workspace.model.workspace.requirement_name,
            "environment": {"name": "test", "kind": "test", "base_url": "http://127.0.0.1:9"},
            "executions": [{
                "run_id": "run-sensitive",
                "execution_id": "execution-sensitive",
                "scenario_id": "SCN-PING-001",
                "scenario_instance_id": "SCN-PING-001",
                "operation_sequence": 1,
                "operation": {
                    key: operation[key]
                    for key in ("source_id", "operation_id", "method", "path")
                },
                "case_id": operation["case_id"],
                "dataset_id": operation["dataset_id"],
                "scenario_status": "passed",
                "request": {"exceptionFileToken": "unsafe"},
            }],
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "bdd_framework.orchestration.service.run_pipeline",
        lambda **kwargs: PipelineResult(
            (),
            (report,),
            0,
            None,
            "run-sensitive",
            summary,
        ),
    )

    state, _ = run_gated_pipeline(workspace)

    assert state.gates["G9"].status == GateStatus.BLOCKED
    assert state.gates["G9"].summary == "执行证据包含未脱敏敏感值"


def test_g9_passes_only_for_complete_run_isolated_evidence(workspace_factory, monkeypatch):
    _, workspace = _reviewable_workspace(workspace_factory)
    _approve_through_data(workspace)
    approve_execution(workspace, reviewer="tester", note="确认在测试环境执行当前全部场景")
    binding = yaml.safe_load(next(workspace.binding_dir().rglob("*.bindings.yaml")).read_text(encoding="utf-8"))["bindings"][0]
    operation = binding["operations"][0]
    run_id = "run-complete"
    summary = workspace.run_evidence_dir(run_id) / ArtifactNames.EXECUTION_SUMMARY
    summary.parent.mkdir(parents=True, exist_ok=True)
    summary.write_text(yaml.safe_dump({
        "schema_version": "2.0",
        "framework_version": "2.0.0",
        "run_id": run_id,
        "project_name": workspace.model.workspace.project_name,
        "requirement_name": workspace.model.workspace.requirement_name,
        "environment": {"name": "test", "kind": "test", "base_url": "http://127.0.0.1:9"},
        "executions": [{
            "run_id": run_id,
            "execution_id": "execution-complete",
            "scenario_id": "SCN-PING-001",
            "scenario_instance_id": "SCN-PING-001",
            "operation_sequence": 1,
            "operation": {key: operation[key] for key in ("source_id", "operation_id", "method", "path")},
            "case_id": operation["case_id"],
            "dataset_id": operation["dataset_id"],
            "scenario_status": "passed",
        }],
    }), encoding="utf-8")
    report_dir = workspace.run_quality_report_dir(run_id)
    report_dir.mkdir(parents=True, exist_ok=True)
    names = (
        ArtifactNames.CANDIDATE_MATRIX,
        ArtifactNames.TRACE_MATRIX,
        ArtifactNames.COVERAGE_SUMMARY,
        ArtifactNames.HUMAN_REPORT,
        ArtifactNames.FAILED_CASES,
        ArtifactNames.UNIFIED_REPORT,
    )
    reports = tuple(report_dir / name for name in names)
    for report in reports:
        report.write_text("complete\n", encoding="utf-8")
    performance = workspace.run_evidence_dir(run_id) / ArtifactNames.PERFORMANCE_SUMMARY
    performance.write_text(yaml.safe_dump({
        "schema_version": "1.0",
        "framework_version": "2.0.0",
        "run_id": run_id,
        "project_name": workspace.model.workspace.project_name,
        "requirement_name": workspace.model.workspace.requirement_name,
        "environment": {"name": "test", "kind": "test", "base_url": "http://127.0.0.1:9"},
        "timings_ms": {},
        "counts": {},
    }), encoding="utf-8")
    workspace.latest_run_manifest_path().write_text(yaml.safe_dump(
        LatestRunManifest(
            run_id=run_id,
            execution_summary=str(summary),
            project_name=workspace.model.workspace.project_name,
            requirement_name=workspace.model.workspace.requirement_name,
            environment={"name": "test", "kind": "test", "base_url": "http://127.0.0.1:9"},
            report_dir=str(report_dir),
            reports=[str(path) for path in reports],
        ).model_dump(mode="json")
    ), encoding="utf-8")
    monkeypatch.setattr(
        "bdd_framework.orchestration.service.run_pipeline",
        lambda **kwargs: PipelineResult((), reports, 0, None, run_id, summary),
    )

    state, _ = run_gated_pipeline(workspace)

    assert state.gates["G9"].status == GateStatus.PASSED

    reports[0].write_text("tampered\n", encoding="utf-8")
    state = refresh_orchestration_state(workspace)

    assert state.gates["G9"].status == GateStatus.BLOCKED
    assert "内容指纹发生变化" in state.gates["G9"].summary
    assert state.history[-1].event == "g9_evidence_invalidated"


def test_pipeline_reuses_reviewed_bindings_without_regeneration(workspace_factory, monkeypatch):
    roots, workspace = _reviewable_workspace(workspace_factory)
    prepared_binding = workspace.binding_dir() / "reviewed.bindings.yaml"
    prepared_binding.parent.mkdir(parents=True, exist_ok=True)
    prepared_binding.write_text("reviewed: true\n", encoding="utf-8")

    monkeypatch.setattr(
        "bdd_framework.application.pipeline.generate_from_openapi",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("cases must not be regenerated")),
    )
    monkeypatch.setattr(
        "bdd_framework.application.pipeline.generate_bindings",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("bindings must not be regenerated")),
    )
    monkeypatch.setattr(
        "bdd_framework.application.pipeline.compile_bindings",
        lambda *args, **kwargs: SimpleNamespace(feature_paths=[]),
    )
    monkeypatch.setattr(
        "bdd_framework.application.pipeline.run_behave",
        lambda **kwargs: SimpleNamespace(exit_code=0),
    )
    monkeypatch.setattr(
        "bdd_framework.application.pipeline.generate_quality_reports",
        lambda *args, **kwargs: [],
    )

    result = run_application_pipeline(clean=False, workspace=workspace, generate_assets=False)

    assert result.behave_exit_code == 0
    assert prepared_binding.read_text(encoding="utf-8") == "reviewed: true\n"
