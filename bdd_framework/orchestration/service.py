"""Deterministic orchestration state, approval gates, and guarded pipeline entrypoint."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from time import perf_counter

from bdd_framework.application.pipeline import PipelineResult, PipelineStageError, run_pipeline
from bdd_framework.binding.generator import generate_bindings
from bdd_framework.config.workspace import WorkspaceConfig, WorkspaceConfigError
from bdd_framework.domain import ArtifactNames, BindingStatus, ScenarioScope
from bdd_framework.infrastructure.yaml import dump_yaml, load_yaml
from bdd_framework.openapi.generator import generate_from_openapi
from bdd_framework.openapi.index import build_operation_index
from bdd_framework.orchestration.evidence import (
    G9_REPORT_NAMES,
    check_g9_from_pipeline,
    g9_evidence_hash,
)
from bdd_framework.orchestration.models import (
    ExecutionApproval,
    GateId,
    GateRecord,
    GateStatus,
    HistoryEvent,
    OrchestrationState,
)
from bdd_framework.orchestration.refresh import (
    binding_readiness,
    data_readiness,
    environment_hash,
    execution_approval_fingerprint,
    expectation_hash,
    hash_json,
    hash_paths,
    load_binding_documents,
    refresh_state,
    reset_gate,
    set_gate,
    side_effect_snapshot,
    workspace_identity_hash,
    _evidence_paths,
)
from bdd_framework.infrastructure.workspace_lock import workspace_lock


GATE_TITLES: dict[str, str] = {
    "G0": "输入安全与材料存在性",
    "G1": "需求完整性人工确认",
    "G2": "测试设计人工确认",
    "G3": "Binding 人工确认与结构校验",
    "G4": "测试数据证据人工确认",
    "G5": "编译与 dry-run",
    "G6": "数据库写入与副作用授权",
    "G7": "业务预期锁定",
    "G8": "有限次数失败迭代",
    "G9": "报告完整性",
}
HUMAN_GATES = {"G1", "G2", "G4", "G6"}


def state_path(workspace: WorkspaceConfig) -> Path:
    return workspace.orchestration_dir() / "state.yaml"


def initialize_orchestration(
    workspace: WorkspaceConfig,
    *,
    reset: bool = False,
    reviewer: str | None = None,
) -> OrchestrationState:
    """Create or refresh a persistent orchestration session."""
    with workspace_lock(workspace, "ai init"):
        path = state_path(workspace)
        if path.exists() and not reset:
            state = _load_state(path)
        else:
            state = OrchestrationState(
                gates={gate_id: GateRecord(gate_id=gate_id, title=title) for gate_id, title in GATE_TITLES.items()},
                max_failure_iterations=workspace.orchestration()["max_failure_iterations"],
                reviewer=(reviewer or "").strip(),
            )
            state.history.append(HistoryEvent(event="session_initialized", detail="AI 编排会话已初始化"))
        if reviewer:
            if state.reviewer and state.reviewer != reviewer.strip():
                raise WorkspaceConfigError(f"当前 workspace 已登记评审人 {state.reviewer}，不能改为其他身份")
            state.reviewer = reviewer.strip()
        refresh_state(state, workspace)
        _save_state(state, workspace)
        return state


def load_orchestration_state(workspace: WorkspaceConfig) -> OrchestrationState:
    """Read the persisted orchestration state without refresh or filesystem writes."""
    path = state_path(workspace)
    if not path.exists():
        raise WorkspaceConfigError("尚未初始化 AI 编排会话；请先执行 ai init")
    return _load_state(path)


def refresh_orchestration_state(workspace: WorkspaceConfig) -> OrchestrationState:
    """Explicitly refresh derived gates and persist the resulting state."""
    with workspace_lock(workspace, "ai refresh"):
        state = load_orchestration_state(workspace)
        refresh_state(state, workspace)
        _save_state(state, workspace)
        return state


def approve_gate(
    workspace: WorkspaceConfig,
    gate_id: GateId,
    *,
    reviewer: str,
    note: str,
) -> OrchestrationState:
    with workspace_lock(workspace, f"ai approve {gate_id}"):
        state = refresh_orchestration_state(workspace)
        _require_reviewer(state, reviewer)
        if gate_id not in HUMAN_GATES:
            raise WorkspaceConfigError(f"{gate_id} 是自动门禁，不接受人工 approve")
        _require_human_gate_prerequisite(state, gate_id)
        if gate_id == "G4":
            ready, detail, evidence = data_readiness(workspace)
            if not ready:
                raise WorkspaceConfigError(f"G4 测试数据尚不可确认：{detail}")
            evidence_hash = state.input_hashes.get("data", "")
        elif gate_id == "G6":
            if state.gates["G6"].status == GateStatus.NOT_APPLICABLE:
                return state
            side_effects = side_effect_snapshot(workspace)
            evidence = [json.dumps(item, ensure_ascii=False, sort_keys=True) for item in side_effects]
            evidence_hash = state.input_hashes.get("side_effects", "")
        else:
            key = "requirements" if gate_id == "G1" else "design"
            evidence_hash = state.input_hashes.get(key, "")
            evidence = _evidence_paths(workspace, key)
            if not evidence_hash:
                raise WorkspaceConfigError(f"{gate_id} 没有可确认的外置证据")

        gate = state.gates[gate_id]
        gate.status = GateStatus.APPROVED
        gate.summary = note
        gate.evidence_hash = evidence_hash
        gate.evidence = evidence
        gate.reviewer = reviewer
        gate.reviewed_at = datetime.now(timezone.utc)
        state.history.append(
            HistoryEvent(event=f"{gate_id.lower()}_approved", detail=f"{reviewer}: {note}", evidence=evidence)
        )
        state.execution_approval = None
        if gate_id == "G2":
            _pass_expectation_lock(state)
        elif gate_id == "G4":
            expectation_gate = state.gates["G7"]
            expectation_gate.status = GateStatus.PASSED
            expectation_gate.summary = "设计态预期、Binding 断言与期望状态已锁定；预期变更将使 G4/G7 失效"
            expectation_gate.evidence_hash = expectation_hash(workspace)
            expectation_gate.evidence = sorted(set(state.gates["G2"].evidence + evidence))
        _save_state(state, workspace)
        return state


def approve_execution(
    workspace: WorkspaceConfig,
    *,
    reviewer: str,
    note: str,
    tags: str | None = None,
    allure: bool = False,
) -> OrchestrationState:
    """Create one execution authorization bound to the current reviewed workspace state."""
    with workspace_lock(workspace, "ai approve-execution"):
        state = refresh_orchestration_state(workspace)
        _require_reviewer(state, reviewer)
        if state.retry_analysis_required:
            raise WorkspaceConfigError("上次失败尚未记录根因和受控修改，不允许确认下一次执行")
        _require_pre_execution_gates(state)
        if workspace.model.environment.kind == "release":
            raise WorkspaceConfigError("environment.kind=release 为生产环境，当前版本禁止正式执行")
        state.execution_approval = ExecutionApproval(
            reviewer=reviewer,
            note=note,
            tags=tags,
            allure=allure,
            fingerprint=execution_approval_fingerprint(state, tags=tags, allure=allure),
        )
        state.history.append(HistoryEvent(event="execution_approved", detail=f"{reviewer}: {note}"))
        _save_state(state, workspace)
        return state


def prepare_execution_assets(workspace: WorkspaceConfig) -> OrchestrationState:
    """Generate OpenAPI assets and candidate bindings after requirement/design approval."""
    with workspace_lock(workspace, "ai prepare"):
        state = load_orchestration_state(workspace)
        operations = build_operation_index(workspace=workspace)
        refresh_state(state, workspace, openapi_operations=operations)
        _save_state(state, workspace)
        _require_status(state, "G0", {GateStatus.PASSED})
        _require_status(state, "G1", {GateStatus.APPROVED})
        _require_status(state, "G2", {GateStatus.APPROVED})
        prepared_input_hashes = {
            "openapi": hash_paths(workspace.openapi_inputs()),
            "design": hash_paths(workspace.design_feature_inputs()),
        }
        preserve_confirmed = bool(state.prepared_input_hashes) and all(
            state.prepared_input_hashes.get(key) == value
            for key, value in prepared_input_hashes.items()
        )
        generated = generate_from_openapi(operations=operations, workspace=workspace)
        bindings = generate_bindings(
            workspace.design_feature_inputs(),
            workspace.binding_dir(),
            operations=operations,
            workspace=workspace,
            preserve_confirmed=preserve_confirmed,
        )
        state.prepared_input_hashes = prepared_input_hashes
        state.execution_approval = None
        state.history.append(
            HistoryEvent(
                event="execution_assets_prepared",
                detail=f"生成 {len(generated)} 组 Case/Dataset 和 {len(bindings)} 个 Binding 文档",
            )
        )
        refresh_state(state, workspace, openapi_operations=operations)
        _save_state(state, workspace)
        return state


def record_failure_analysis(
    workspace: WorkspaceConfig,
    *,
    cause: str,
    action: str,
    evidence: list[str] | None = None,
) -> OrchestrationState:
    with workspace_lock(workspace, "ai failure-note"):
        state = refresh_orchestration_state(workspace)
        if not state.retry_analysis_required:
            raise WorkspaceConfigError("当前没有待分析的失败执行")
        if state.failure_iterations >= state.max_failure_iterations:
            raise WorkspaceConfigError(
                f"失败修正已达到上限 {state.max_failure_iterations}，不允许继续提交修正并重试"
            )
        detail = f"根因：{cause}\n受控修改：{action}"
        state.failure_iterations += 1
        state.history.append(
            HistoryEvent(event="failure_analyzed", detail=detail, evidence=evidence or [])
        )
        state.retry_analysis_required = False
        state.execution_approval = None
        set_gate(
            state, "G8", GateStatus.PASSED,
            f"失败修正 {state.failure_iterations}/{state.max_failure_iterations}，允许执行本轮受控重试",
        )
        _save_state(state, workspace)
        return state


def run_gated_pipeline(
    workspace: WorkspaceConfig,
    *,
    tags: str | None = None,
    allure: bool = False,
    emit=None,
) -> tuple[OrchestrationState, PipelineResult]:
    """Run the deterministic pipeline only after every pre-execution gate passes."""
    with workspace_lock(workspace, "ai pipeline"):
        state = refresh_orchestration_state(workspace)
        if workspace.model.environment.kind == "release":
            raise WorkspaceConfigError("environment.kind=release 为生产环境，当前版本禁止正式执行")
        if state.retry_analysis_required:
            raise WorkspaceConfigError("上次失败尚未记录根因和受控修改，不允许再次执行")
        approval = state.execution_approval
        if approval is None or approval.consumed_at is not None:
            raise WorkspaceConfigError("本次正式执行尚未取得用户确认；请先执行 ai approve-execution")
        _require_pre_execution_gates(state)
        if approval.fingerprint != execution_approval_fingerprint(state, tags=tags, allure=allure):
            state.execution_approval = None
            _save_state(state, workspace)
            raise WorkspaceConfigError("正式执行确认对应的需求、资产、环境或执行范围已变化，必须重新确认")
        approval.consumed_at = datetime.now(timezone.utc)
        state.history.append(HistoryEvent(event="execution_approval_consumed", detail=approval.note))
        _save_state(state, workspace)

        try:
            result = run_pipeline(
                clean=False,
                tags=tags,
                allure=allure,
                emit=emit,
                workspace=workspace,
                generate_assets=False,
            )
        except Exception as exc:
            if isinstance(exc, PipelineStageError) and exc.stage in {"compile", "dry-run"}:
                state.gates["G5"].status = GateStatus.BLOCKED
                state.gates["G5"].summary = str(exc)
            elif isinstance(exc, PipelineStageError):
                state.gates["G5"].status = GateStatus.PASSED
                state.gates["G5"].summary = "资产一致性校验、compile 与 dry-run 已通过"
            state.gates["G9"].status = GateStatus.BLOCKED
            state.gates["G9"].summary = "本轮 pipeline 异常，未形成完整报告证据"
            state.gates["G9"].evidence_hash = ""
            if not isinstance(exc, PipelineStageError) or exc.stage not in {"compile", "dry-run"}:
                _record_failure(state, f"pipeline exception: {exc}")
            _save_state(state, workspace)
            raise

        state.last_exit_code = result.behave_exit_code
        state.last_run_id = result.run_id
        if result.behave_exit_code and not result.run_id:
            state.gates["G5"].status = GateStatus.BLOCKED
            state.gates["G5"].summary = "dry-run 未通过，未开始正式执行"
            state.gates["G9"].status = GateStatus.BLOCKED
            state.gates["G9"].summary = "dry-run 未通过，未形成正式 run"
            state.gates["G9"].evidence_hash = ""
        elif result.behave_exit_code:
            state.gates["G5"].status = GateStatus.PASSED
            state.gates["G5"].summary = "资产一致性校验、compile 与 dry-run 已通过"
            state.gates["G9"].status = GateStatus.BLOCKED
            state.gates["G9"].summary = "执行未成功，等待失败分析和受控迭代"
            state.gates["G9"].evidence_hash = ""
            _record_failure(state, f"behave exit code: {result.behave_exit_code}")
        else:
            state.gates["G5"].status = GateStatus.PASSED
            state.gates["G5"].summary = "资产一致性校验、compile 与 dry-run 已通过"
            complete, completion_summary = check_g9_from_pipeline(
                workspace,
                run_id=result.run_id,
                execution_summary_path=result.execution_summary_path,
                report_paths=result.report_paths,
                tags=tags,
            )
            state.gates["G9"].status = GateStatus.PASSED if complete else GateStatus.BLOCKED
            if complete:
                state.gates["G9"].summary = "run 隔离执行证据和互斥统计报告完整，脱敏检查通过"
                state.gates["G9"].evidence_hash = g9_evidence_hash(
                    workspace,
                    summary_path=result.execution_summary_path,
                    report_paths=result.report_paths,
                )
            else:
                state.gates["G9"].summary = completion_summary
                state.gates["G9"].evidence_hash = ""
            state.gates["G9"].evidence = [
                *([str(result.execution_summary_path)] if result.execution_summary_path else []),
                *(str(path) for path in result.report_paths),
            ]
            state.retry_analysis_required = False
        _save_state(state, workspace)
        return state, result


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _pass_expectation_lock(state: OrchestrationState) -> None:
    gate = state.gates["G7"]
    gate.status = GateStatus.PASSED
    gate.summary = "业务预期已随 G2 测试设计确认锁定；设计变更将自动失效"
    gate.evidence_hash = state.input_hashes.get("design", "")
    gate.evidence = list(state.gates["G2"].evidence)


def _record_failure(state: OrchestrationState, detail: str) -> None:
    state.retry_analysis_required = True
    state.history.append(HistoryEvent(event="execution_failed", detail=detail))
    if state.failure_iterations >= state.max_failure_iterations:
        set_gate(state, "G8", GateStatus.BLOCKED, f"失败修正已达到上限 {state.max_failure_iterations}")
    else:
        set_gate(
            state, "G8", GateStatus.PASSED,
            f"执行失败，尚可进行 {state.max_failure_iterations - state.failure_iterations} 轮受控修正",
        )


def _require_reviewer(state: OrchestrationState, reviewer: str) -> None:
    value = reviewer.strip()
    if not value:
        raise WorkspaceConfigError("评审署名不能为空")
    if state.reviewer and state.reviewer != value:
        raise WorkspaceConfigError(f"当前 workspace 已登记评审人 {state.reviewer}，不能使用 {value}")
    if not state.reviewer:
        state.reviewer = value


def _require_human_gate_prerequisite(state: OrchestrationState, gate_id: str) -> None:
    prerequisites = {
        "G1": ("G0", {GateStatus.PASSED}),
        "G2": ("G1", {GateStatus.APPROVED}),
        "G4": ("G3", {GateStatus.PASSED}),
        "G6": ("G4", {GateStatus.APPROVED}),
    }
    prerequisite = prerequisites.get(gate_id)
    if prerequisite:
        _require_status(state, prerequisite[0], prerequisite[1])


def _require_pre_execution_gates(state: OrchestrationState) -> None:
    for gate_id, statuses in (
        ("G0", {GateStatus.PASSED}),
        ("G1", {GateStatus.APPROVED}),
        ("G2", {GateStatus.APPROVED}),
        ("G3", {GateStatus.PASSED}),
        ("G4", {GateStatus.APPROVED}),
        ("G6", {GateStatus.APPROVED, GateStatus.NOT_APPLICABLE}),
        ("G7", {GateStatus.PASSED}),
        ("G8", {GateStatus.PASSED}),
    ):
        _require_status(state, gate_id, statuses)


def _require_status(state: OrchestrationState, gate_id: str, allowed: set[GateStatus]) -> None:
    gate = state.gates[gate_id]
    if gate.status not in allowed:
        values = ", ".join(item.value for item in allowed)
        raise WorkspaceConfigError(
            f"{gate_id} {gate.title} 当前为 {gate.status.value}，要求：{values}；{gate.summary}"
        )


def _load_state(path: Path) -> OrchestrationState:
    return OrchestrationState.model_validate(load_yaml(path))


def _save_state(state: OrchestrationState, workspace: WorkspaceConfig) -> None:
    from datetime import datetime, timezone
    state.updated_at = datetime.now(timezone.utc)
    dump_yaml(state_path(workspace), state.model_dump(mode="json"))
