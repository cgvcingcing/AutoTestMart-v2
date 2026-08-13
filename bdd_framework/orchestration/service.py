"""Deterministic orchestration state, approval gates, and guarded pipeline entrypoint."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter
from typing import Iterable

from bdd_framework.application.pipeline import PipelineResult, PipelineStageError, run_pipeline
from bdd_framework.application.report_service import validate_execution_evidence
from bdd_framework.bdd.examples import expand_for_examples, find_placeholders
from bdd_framework.binding.generator import generate_bindings
from bdd_framework.binding.repository import load_binding_documents
from bdd_framework.config.workspace import WorkspaceConfig, WorkspaceConfigError, validate_workspace_inputs
from bdd_framework.config.redaction import contains_unredacted_sensitive_data
from bdd_framework.domain import (
    ArtifactNames,
    BindingStatus,
    ExecutionSummary,
    LatestRunManifest,
    ScenarioScope,
)
from bdd_framework.infrastructure.yaml import dump_yaml, load_yaml
from bdd_framework.openapi.generator import generate_from_openapi
from bdd_framework.openapi.index import build_operation_index, operations_require_authentication
from bdd_framework.orchestration.models import (
    ExecutionApproval,
    GateId,
    GateRecord,
    GateStatus,
    HistoryEvent,
    OrchestrationState,
)
from bdd_framework.runtime.cases import load_cases, load_datasets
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
G9_REPORT_NAMES = (
    ArtifactNames.CANDIDATE_MATRIX,
    ArtifactNames.TRACE_MATRIX,
    ArtifactNames.COVERAGE_SUMMARY,
    ArtifactNames.HUMAN_REPORT,
    ArtifactNames.FAILED_CASES,
    ArtifactNames.UNIFIED_REPORT,
)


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
        _refresh_state(state, workspace)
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
        _refresh_state(state, workspace)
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
            ready, detail, evidence = _data_readiness(workspace)
            if not ready:
                raise WorkspaceConfigError(f"G4 测试数据尚不可确认：{detail}")
            evidence_hash = state.input_hashes.get("data", "")
        elif gate_id == "G6":
            if state.gates["G6"].status == GateStatus.NOT_APPLICABLE:
                return state
            side_effects = _side_effect_snapshot(workspace)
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
            expectation_gate.evidence_hash = _expectation_hash(workspace)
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
            fingerprint=_execution_approval_fingerprint(state, tags=tags, allure=allure),
        )
        state.history.append(HistoryEvent(event="execution_approved", detail=f"{reviewer}: {note}"))
        _save_state(state, workspace)
        return state


def prepare_execution_assets(workspace: WorkspaceConfig) -> OrchestrationState:
    """Generate OpenAPI assets and candidate bindings after requirement/design approval."""
    with workspace_lock(workspace, "ai prepare"):
        state = load_orchestration_state(workspace)
        operations = build_operation_index(workspace=workspace)
        _refresh_state(state, workspace, openapi_operations=operations)
        _save_state(state, workspace)
        _require_status(state, "G0", {GateStatus.PASSED})
        _require_status(state, "G1", {GateStatus.APPROVED})
        _require_status(state, "G2", {GateStatus.APPROVED})
        prepared_input_hashes = {
            "openapi": _hash_paths(workspace.openapi_inputs()),
            "design": _hash_paths(workspace.design_feature_inputs()),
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
        _refresh_state(state, workspace, openapi_operations=operations)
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
        _set_gate(
            state,
            "G8",
            GateStatus.PASSED,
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
        if approval.fingerprint != _execution_approval_fingerprint(state, tags=tags, allure=allure):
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
            summary_path = result.execution_summary_path
            complete, completion_summary = _g9_completeness(
                workspace,
                result,
                tags=tags,
            )
            state.gates["G9"].status = GateStatus.PASSED if complete else GateStatus.BLOCKED
            if complete:
                state.gates["G9"].summary = "run 隔离执行证据和互斥统计报告完整，脱敏检查通过"
                state.gates["G9"].evidence_hash = _g9_evidence_hash(
                    workspace,
                    summary_path=summary_path,
                    report_paths=result.report_paths,
                )
            else:
                state.gates["G9"].summary = completion_summary
                state.gates["G9"].evidence_hash = ""
            state.gates["G9"].evidence = [
                *([str(summary_path)] if summary_path else []),
                *(str(path) for path in result.report_paths),
            ]
            state.retry_analysis_required = False
        _save_state(state, workspace)
        return state, result


def _refresh_state(
    state: OrchestrationState,
    workspace: WorkspaceConfig,
    *,
    openapi_operations=None,
) -> None:
    refresh_started = perf_counter()
    current_hashes = {
        "identity": _workspace_identity_hash(workspace),
        "requirements": _hash_paths(workspace.requirement_evidence_files()),
        "openapi": _hash_paths(workspace.openapi_inputs()),
        "design": _hash_paths(workspace.design_feature_inputs()),
        "bindings": _hash_paths([workspace.binding_dir()]),
        "data": _hash_paths([workspace.case_dir(), workspace.dataset_dir()]),
        "environment": _environment_hash(workspace),
    }
    try:
        binding_documents = load_binding_documents(workspace.binding_dir())
        binding_load_error: Exception | None = None
    except Exception as exc:
        binding_documents = []
        binding_load_error = exc
    side_effects = _side_effect_snapshot(
        workspace,
        documents=binding_documents,
        load_error=binding_load_error,
    )
    current_hashes["side_effects"] = _hash_json(side_effects)
    previous_environment_hash = state.input_hashes.get("environment", "")
    state.input_hashes = current_hashes
    state.max_failure_iterations = workspace.orchestration()["max_failure_iterations"]
    _invalidate_changed_approval(state, "G1", current_hashes["requirements"], ("G2", "G3", "G4", "G5", "G7", "G9"))
    _invalidate_changed_approval(state, "G2", current_hashes["design"], ("G3", "G4", "G5", "G7", "G9"))
    if state.gates["G4"].status == GateStatus.APPROVED:
        current_expectation_hash = _expectation_hash(
            workspace,
            documents=binding_documents,
            load_error=binding_load_error,
        )
        if state.gates["G7"].evidence_hash != current_expectation_hash:
            _reset_gate(state.gates["G4"], "业务预期发生变化，测试数据证据必须重新评审")
            _reset_gate(state.gates["G7"], "禁止静默修改业务预期；必须通过 G4 重新确认")
            state.history.append(
                HistoryEvent(event="expectation_lock_invalidated", detail="设计、断言或期望状态指纹发生变化")
            )
    _invalidate_changed_approval(state, "G4", current_hashes["data"], ("G5", "G9"))
    _invalidate_changed_approval(
        state,
        "G6",
        current_hashes["side_effects"],
        ("G5", "G9"),
    )
    if previous_environment_hash and previous_environment_hash != current_hashes["environment"]:
        for gate_id in ("G4", "G5", "G6", "G9"):
            _reset_gate(state.gates[gate_id], "执行环境变化，必须针对新环境重新确认")
        state.execution_approval = None
        state.history.append(HistoryEvent(event="environment_changed", detail="环境名称、类型或 base_url 发生变化"))

    input_errors = validate_workspace_inputs(workspace)
    if not current_hashes["requirements"] and not any("需求材料" in item for item in input_errors):
        input_errors.append("未发现需求材料")
    if not current_hashes["openapi"] and not any("OpenAPI" in item for item in input_errors):
        input_errors.append("未发现 OpenAPI 文档")
    if current_hashes["openapi"] and not any("OpenAPI" in item for item in input_errors):
        try:
            operations = (
                openapi_operations
                if openapi_operations is not None
                else build_operation_index(workspace=workspace)
            )
            if not operations:
                input_errors.append("OpenAPI 文档没有可执行 operation")
            elif operations_require_authentication(operations) and not workspace.model.environment.headers:
                input_errors.append("OpenAPI 声明了鉴权，但 environment.headers 未配置鉴权信息")
        except Exception as exc:
            input_errors.append(f"OpenAPI 校验失败：{exc}")
    if input_errors:
        _set_gate(state, "G0", GateStatus.BLOCKED, "；".join(input_errors))
    else:
        _set_gate(state, "G0", GateStatus.PASSED, "需求材料和 OpenAPI 输入均存在")

    if state.execution_approval and (
        state.execution_approval.fingerprint != _execution_approval_fingerprint(
            state,
            tags=state.execution_approval.tags,
            allure=state.execution_approval.allure,
        )
    ):
        state.execution_approval = None
        state.history.append(HistoryEvent(event="execution_approval_invalidated", detail="需求、资产或环境发生变化"))

    prepared_inputs_current = all(
        state.prepared_input_hashes.get(key) == current_hashes[key]
        and bool(current_hashes[key])
        for key in ("openapi", "design")
    )
    if not prepared_inputs_current:
        summary = "当前 OpenAPI/设计尚未执行 ai prepare，或输入已变化，必须重新生成并评审 Binding"
        previously_prepared = bool(state.prepared_input_hashes)
        if previously_prepared and state.gates["G3"].summary != summary:
            for gate_id in ("G3", "G4", "G5", "G7", "G9"):
                _reset_gate(state.gates[gate_id], summary if gate_id == "G3" else "上游 G3 资产版本失效")
            state.history.append(
                HistoryEvent(
                    event="prepared_assets_invalidated",
                    detail="OpenAPI 或设计输入发生变化，必须重新执行 ai prepare",
                )
            )
        binding_status, binding_summary, binding_evidence = GateStatus.PENDING, summary, []
    else:
        binding_status, binding_summary, binding_evidence = _binding_readiness(
            workspace,
            documents=binding_documents,
            load_error=binding_load_error,
        )
    previous_binding_hash = state.gates["G3"].evidence_hash
    current_binding_hash = current_hashes["bindings"]
    if previous_binding_hash and previous_binding_hash != current_binding_hash:
        for gate_id in ("G4", "G5", "G6", "G7", "G9"):
            _reset_gate(state.gates[gate_id], "Binding 受评审内容变化，必须重新完成人工门禁")
        state.history.append(
            HistoryEvent(event="binding_review_invalidated", detail="confirmed Binding 内容指纹发生变化")
        )
    _set_gate(state, "G3", binding_status, binding_summary, binding_evidence)
    if binding_status == GateStatus.PASSED:
        state.gates["G3"].evidence_hash = current_binding_hash

    if not side_effects:
        _set_gate(state, "G6", GateStatus.NOT_APPLICABLE, "未发现 HTTP 或数据库写副作用")
    elif state.gates["G6"].status != GateStatus.APPROVED:
        labels = [str(item["identity"]) for item in side_effects]
        _set_gate(state, "G6", GateStatus.PENDING, f"等待人工授权副作用：{', '.join(labels)}")

    if not (
        state.retry_analysis_required
        and state.failure_iterations >= state.max_failure_iterations
    ):
        _set_gate(
            state,
            "G8",
            GateStatus.PASSED,
            f"失败修正 {state.failure_iterations}/{state.max_failure_iterations}",
        )
    else:
        _set_gate(
            state,
            "G8",
            GateStatus.BLOCKED,
            f"失败迭代已超过上限 {state.max_failure_iterations}",
        )
    _refresh_passed_g9(state, workspace)
    state.last_refresh_duration_ms = round((perf_counter() - refresh_started) * 1000, 3)
    state.updated_at = datetime.now(timezone.utc)


def _binding_readiness(
    workspace: WorkspaceConfig,
    *,
    documents=None,
    load_error: Exception | None = None,
) -> tuple[GateStatus, str, list[str]]:
    if load_error is not None:
        return GateStatus.BLOCKED, f"Binding 校验失败：{load_error}", []
    if documents is None:
        try:
            documents = load_binding_documents(workspace.binding_dir())
        except Exception as exc:
            return GateStatus.BLOCKED, f"Binding 校验失败：{exc}", []
    if not documents:
        return GateStatus.PENDING, "尚未生成 Binding", []
    relevant = [
        binding
        for _, document in documents
        for binding in document.bindings
        if binding.automation_scope in {ScenarioScope.API, ScenarioScope.API_INDIRECT}
    ]
    if not relevant:
        return GateStatus.BLOCKED, "没有可进入接口自动化的 API 场景", [str(path) for path, _ in documents]
    unresolved = [binding.scenario.scenario_id for binding in relevant if binding.binding_status != BindingStatus.CONFIRMED]
    if unresolved:
        return GateStatus.PENDING, f"等待人工 confirmed：{', '.join(unresolved)}", [str(path) for path, _ in documents]
    return GateStatus.PASSED, f"{len(relevant)} 个 API 场景 Binding 已人工确认", [str(path) for path, _ in documents]


def _data_readiness(workspace: WorkspaceConfig) -> tuple[bool, str, list[str]]:
    try:
        cases = load_cases(workspace)
        datasets = load_datasets(workspace)
        documents = load_binding_documents(workspace.binding_dir())
    except Exception as exc:
        return False, str(exc), []
    issues: list[str] = []
    evidence: set[str] = set()
    for _, document in documents:
        for binding in document.bindings:
            if binding.binding_status != BindingStatus.CONFIRMED:
                continue
            binding_payload = binding.model_dump(mode="python", exclude_none=True)
            examples = binding_payload.get("examples", []) or []
            for operation in binding_payload.get("operations", []) or []:
                resolved_operations = (
                    expand_for_examples(operation, examples)
                    if find_placeholders(operation)
                    else [(operation, None)]
                )
                for resolved_operation, _ in resolved_operations:
                    case_id = str(resolved_operation.get("case_id", ""))
                    case = cases.get(case_id)
                    if case is None:
                        issues.append(f"缺少 Case：{case_id}")
                    elif case.get("unresolved_fields"):
                        issues.append(f"Case {case_id} 未解决：{case['unresolved_fields']}")
                    elif case is not None:
                        _append_missing_evidence(issues, f"Case {case_id}", case)
                    dataset_id = resolved_operation.get("dataset_id")
                    if dataset_id:
                        dataset = datasets.get(str(dataset_id))
                        if dataset is None:
                            issues.append(f"缺少 Dataset：{dataset_id}")
                        elif dataset.get("unresolved_fields"):
                            issues.append(f"Dataset {dataset_id} 未解决：{dataset['unresolved_fields']}")
                        else:
                            _append_missing_evidence(issues, f"Dataset {dataset_id}", dataset)
    for directory in (workspace.case_dir(), workspace.dataset_dir()):
        if directory.exists():
            evidence.update(str(path) for path in directory.rglob("*.yaml"))
    return not issues, "；".join(issues) if issues else "已引用测试数据均有明确证据且无 unresolved_fields", sorted(evidence)


def _append_missing_evidence(issues: list[str], label: str, asset: dict) -> None:
    required = {str(item) for item in asset.get("evidence_required_fields", []) or []}
    provided = {
        str(item.get("field"))
        for item in asset.get("evidence", []) or []
        if isinstance(item, dict) and item.get("source_ref")
    }
    missing = sorted(required - provided)
    if missing:
        issues.append(f"{label} 缺少字段证据：{missing}")


def _side_effect_snapshot(
    workspace: WorkspaceConfig,
    *,
    documents=None,
    load_error: Exception | None = None,
) -> list[dict[str, object]]:
    effects: list[dict[str, object]] = []
    for instance_name, config in sorted(workspace.databases().items()):
        for database_name, grant in sorted(dict(config.get("access", {})).items()):
            permissions = sorted(
                {str(item) for item in grant.get("permissions", [])}
                & {"insert", "update", "delete"}
            )
            if permissions:
                effects.append({
                    "identity": f"database:{instance_name}:{database_name}",
                    "classification": "mutating",
                    "reason": "database write permissions enabled: " + ",".join(permissions),
                })
    if load_error is not None:
        return effects
    if documents is None:
        try:
            documents = load_binding_documents(workspace.binding_dir())
        except Exception:
            return effects
    for _, document in documents:
        for binding in document.bindings:
            if binding.binding_status != BindingStatus.CONFIRMED:
                continue
            for operation in binding.operations:
                effect = operation.effect
                if effect is None or effect.classification == "read_only":
                    continue
                effects.append({
                    "identity": operation.identity.key,
                    "classification": effect.classification,
                    "reason": effect.reason,
                    "database_mutations": [
                        item.model_dump(mode="json") for item in operation.database_mutations
                    ],
                })
    return effects


def _g9_completeness(
    workspace: WorkspaceConfig,
    result: PipelineResult,
    *,
    tags: str | None,
) -> tuple[bool, str]:
    if tags:
        return False, "使用 --tags 的部分执行不能通过完整闭环 G9"
    if not result.run_id or result.execution_summary_path is None:
        return False, "缺少 run_id 或 Execution summary 路径"
    return _g9_run_evidence_completeness(
        workspace,
        run_id=result.run_id,
        summary_path=result.execution_summary_path,
        report_paths=result.report_paths,
    )


def _g9_run_evidence_completeness(
    workspace: WorkspaceConfig,
    *,
    run_id: str,
    summary_path: Path,
    report_paths: Iterable[Path],
) -> tuple[bool, str]:
    if not summary_path.is_file():
        return False, f"Execution summary 不存在：{summary_path}"
    try:
        summary_payload = load_yaml(summary_path)
        summary = validate_execution_evidence(workspace, summary_path, run_id)
    except Exception as exc:
        return False, f"Execution summary 契约无效：{exc}"
    if summary.run_id != run_id:
        return False, "Execution summary.run_id 与当前 run_id 不一致"
    if summary.errors:
        return False, "Execution summary 包含未解决执行记录错误"
    if not summary.executions:
        return False, "Execution summary 没有任何 operation 执行记录"
    if contains_unredacted_sensitive_data(summary_payload, workspace=workspace):
        return False, "执行证据包含未脱敏敏感值"
    if any(item.run_id != run_id for item in summary.executions):
        return False, "Execution 记录包含其他 run_id"
    if any(item.scenario_status.value != "passed" for item in summary.executions):
        return False, "Execution 记录包含非 passed 终态"

    expected = _expected_execution_keys(workspace)
    actual = {
        (
            item.scenario_instance_id,
            item.operation_sequence,
            item.operation.key,
            item.case_id,
            item.dataset_id,
        )
        for item in summary.executions
    }
    if len(actual) != len(summary.executions):
        return False, "Execution summary 包含重复 operation 执行记录"
    if actual != expected:
        missing = len(expected - actual)
        unexpected = len(actual - expected)
        return False, f"Scenario Instance 执行覆盖不完整：缺少 {missing}，额外 {unexpected}"

    report_dir = workspace.run_quality_report_dir(run_id)
    expected_reports = {
        report_dir / name
        for name in G9_REPORT_NAMES
    }
    actual_reports = {path.resolve() for path in report_paths}
    if actual_reports != {path.resolve() for path in expected_reports}:
        return False, "质量报告集合或 run 隔离目录不符合契约"
    if not all(path.is_file() for path in expected_reports):
        return False, "质量报告文件不完整"
    performance_path = workspace.run_evidence_dir(run_id) / ArtifactNames.PERFORMANCE_SUMMARY
    if not performance_path.is_file():
        return False, "缺少当前 run 的 performance_summary.yaml"
    try:
        performance = load_yaml(performance_path)
    except Exception as exc:
        return False, f"performance_summary.yaml 无法读取：{exc}"
    expected_environment = {
        "name": workspace.model.environment.name,
        "kind": workspace.model.environment.kind,
        "base_url": workspace.model.environment.base_url,
    }
    if (
        not isinstance(performance, dict)
        or performance.get("run_id") != run_id
        or performance.get("project_name") != workspace.model.workspace.project_name
        or performance.get("requirement_name") != workspace.model.workspace.requirement_name
        or performance.get("environment") != expected_environment
    ):
        return False, "performance_summary.yaml 与当前项目、需求、环境或 run_id 不一致"
    try:
        latest = LatestRunManifest.model_validate(load_yaml(workspace.latest_run_manifest_path()))
    except Exception as exc:
        return False, f"latest-run manifest 无效：{exc}"
    if (
        latest.run_id != run_id
        or Path(latest.execution_summary).resolve() != summary_path.resolve()
        or Path(latest.report_dir).resolve() != report_dir.resolve()
        or {Path(path).resolve() for path in latest.reports} != actual_reports
        or latest.project_name != workspace.model.workspace.project_name
        or latest.requirement_name != workspace.model.workspace.requirement_name
        or latest.environment != expected_environment
    ):
        return False, "latest-run manifest 与当前 run 证据不一致"
    return True, "完整"


def _refresh_passed_g9(state: OrchestrationState, workspace: WorkspaceConfig) -> None:
    """Revalidate persisted run evidence before retaining a passed G9 status."""
    gate = state.gates["G9"]
    if gate.status != GateStatus.PASSED:
        return
    run_id = state.last_run_id
    if not run_id:
        _set_gate(state, "G9", GateStatus.BLOCKED, "已通过的 G9 缺少 last_run_id")
        gate.evidence_hash = ""
        state.history.append(
            HistoryEvent(event="g9_evidence_invalidated", detail="已通过的 G9 缺少 last_run_id")
        )
        return
    summary_path = workspace.run_evidence_dir(run_id) / ArtifactNames.EXECUTION_SUMMARY
    report_dir = workspace.run_quality_report_dir(run_id)
    report_paths = tuple(
        report_dir / name
        for name in G9_REPORT_NAMES
    )
    complete, summary = _g9_run_evidence_completeness(
        workspace,
        run_id=run_id,
        summary_path=summary_path,
        report_paths=report_paths,
    )
    if complete:
        current_hash = _g9_evidence_hash(
            workspace,
            summary_path=summary_path,
            report_paths=report_paths,
        )
        if gate.evidence_hash and gate.evidence_hash != current_hash:
            summary = "Execution summary、latest-run 或质量报告内容指纹发生变化"
        else:
            gate.evidence_hash = current_hash
            return
    _set_gate(state, "G9", GateStatus.BLOCKED, f"已通过的 G9 证据失效：{summary}")
    gate.evidence_hash = ""
    gate.evidence = [str(summary_path), *(str(path) for path in report_paths)]
    state.history.append(HistoryEvent(event="g9_evidence_invalidated", detail=summary))


def _g9_evidence_hash(
    workspace: WorkspaceConfig,
    *,
    summary_path: Path,
    report_paths: Iterable[Path],
) -> str:
    return _hash_paths(
        [
            summary_path,
            *report_paths,
            workspace.latest_run_manifest_path(),
            workspace.run_evidence_dir(load_yaml(summary_path)["run_id"]) / ArtifactNames.PERFORMANCE_SUMMARY,
        ]
    )


def _expected_execution_keys(workspace: WorkspaceConfig) -> set[tuple[str, int, str, str, str | None]]:
    expected: set[tuple[str, int, str, str, str | None]] = set()
    for _, document in load_binding_documents(workspace.binding_dir()):
        for binding in document.bindings:
            if (
                binding.binding_status != BindingStatus.CONFIRMED
                or binding.automation_scope not in {ScenarioScope.API, ScenarioScope.API_INDIRECT}
            ):
                continue
            payload = binding.model_dump(mode="python", exclude_none=True)
            examples = payload.get("examples", []) or []
            for operation in payload.get("operations", []) or []:
                expanded = (
                    expand_for_examples(operation, examples)
                    if find_placeholders(operation)
                    else [(operation, None)]
                )
                for resolved, example_index in expanded:
                    instance_id = binding.scenario.scenario_id
                    if example_index is not None:
                        instance_id += f"#example-{example_index + 1:03d}"
                    identity = ":".join((
                        str(resolved["source_id"]),
                        str(resolved["operation_id"]),
                        str(resolved["method"]).upper(),
                        str(resolved["path"]),
                    ))
                    expected.add((
                        instance_id,
                        int(resolved["sequence"]),
                        identity,
                        str(resolved["case_id"]),
                        str(resolved["dataset_id"]) if resolved.get("dataset_id") else None,
                    ))
    return expected


def _record_failure(state: OrchestrationState, detail: str) -> None:
    state.retry_analysis_required = True
    state.history.append(HistoryEvent(event="execution_failed", detail=detail))
    if state.failure_iterations >= state.max_failure_iterations:
        _set_gate(state, "G8", GateStatus.BLOCKED, f"失败修正已达到上限 {state.max_failure_iterations}")
    else:
        _set_gate(
            state,
            "G8",
            GateStatus.PASSED,
            f"执行失败，尚可进行 {state.max_failure_iterations - state.failure_iterations} 轮受控修正",
        )


def _pass_expectation_lock(state: OrchestrationState) -> None:
    gate = state.gates["G7"]
    gate.status = GateStatus.PASSED
    gate.summary = "业务预期已随 G2 测试设计确认锁定；设计变更将自动失效"
    gate.evidence_hash = state.input_hashes.get("design", "")
    gate.evidence = list(state.gates["G2"].evidence)


def _invalidate_changed_approval(
    state: OrchestrationState,
    gate_id: str,
    current_hash: str,
    downstream: tuple[str, ...],
) -> None:
    gate = state.gates[gate_id]
    if gate.status != GateStatus.APPROVED or gate.evidence_hash == current_hash:
        return
    _reset_gate(gate, "证据已变更，必须重新人工确认")
    for downstream_id in downstream:
        target = state.gates[downstream_id]
        if downstream_id == "G6" and target.status == GateStatus.NOT_APPLICABLE:
            continue
        _reset_gate(target, f"上游 {gate_id} 证据变更后失效")
    state.history.append(HistoryEvent(event="approval_invalidated", detail=f"{gate_id} 证据指纹发生变化"))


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


def _require_reviewer(state: OrchestrationState, reviewer: str) -> None:
    value = reviewer.strip()
    if not value:
        raise WorkspaceConfigError("评审署名不能为空")
    if state.reviewer and state.reviewer != value:
        raise WorkspaceConfigError(f"当前 workspace 已登记评审人 {state.reviewer}，不能使用 {value}")
    if not state.reviewer:
        state.reviewer = value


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


def _execution_approval_fingerprint(
    state: OrchestrationState,
    *,
    tags: str | None,
    allure: bool,
) -> str:
    return _hash_json({
        "inputs": {
            key: state.input_hashes.get(key, "")
            for key in (
                "identity",
                "requirements",
                "openapi",
                "design",
                "bindings",
                "data",
                "environment",
                "side_effects",
            )
        },
        "execution": {"tags": tags, "allure": allure},
    })


def _environment_hash(workspace: WorkspaceConfig) -> str:
    environment = workspace.model.environment
    return _hash_json({
        "name": environment.name,
        "kind": environment.kind,
        "base_url": environment.base_url,
    })


def _workspace_identity_hash(workspace: WorkspaceConfig) -> str:
    return _hash_json({
        "project_name": workspace.model.workspace.project_name,
        "requirement_name": workspace.model.workspace.requirement_name,
    })


def _require_status(state: OrchestrationState, gate_id: str, allowed: set[GateStatus]) -> None:
    gate = state.gates[gate_id]
    if gate.status not in allowed:
        values = ", ".join(item.value for item in allowed)
        raise WorkspaceConfigError(
            f"{gate_id} {gate.title} 当前为 {gate.status.value}，要求：{values}；{gate.summary}"
        )


def _set_gate(
    state: OrchestrationState,
    gate_id: str,
    status: GateStatus,
    summary: str,
    evidence: list[str] | None = None,
) -> None:
    gate = state.gates[gate_id]
    if gate.status == GateStatus.APPROVED and status in {GateStatus.PENDING, GateStatus.PASSED}:
        return
    gate.status = status
    gate.summary = summary
    if evidence is not None:
        gate.evidence = evidence


def _reset_gate(gate: GateRecord, summary: str) -> None:
    gate.status = GateStatus.PENDING
    gate.summary = summary
    gate.evidence_hash = ""
    gate.evidence = []
    gate.reviewer = ""
    gate.reviewed_at = None


def _evidence_paths(workspace: WorkspaceConfig, key: str) -> list[str]:
    paths = (
        workspace.requirement_evidence_files()
        if key == "requirements"
        else workspace.design_feature_inputs()
    )
    return [str(path) for path in _files(paths)]


def _hash_paths(paths: Iterable[Path]) -> str:
    files = _files(paths)
    if not files:
        return ""
    digest = sha256()
    for path in files:
        digest.update(str(path.resolve()).encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _files(paths: Iterable[Path]) -> list[Path]:
    files: list[Path] = []
    for path in paths:
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files.extend(item for item in path.rglob("*") if item.is_file() and not item.name.startswith("."))
    return sorted(set(files))


def _hash_json(value: object) -> str:
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _expectation_hash(
    workspace: WorkspaceConfig,
    *,
    documents=None,
    load_error: Exception | None = None,
) -> str:
    """Hash business expectations while excluding ordinary request-data corrections."""
    payload: dict[str, object] = {
        "design_hash": _hash_paths(workspace.design_feature_inputs()),
        "binding_expectations": [],
        "dataset_expectations": {},
    }
    if load_error is not None:
        return ""
    try:
        binding_expectations = []
        if documents is None:
            documents = load_binding_documents(workspace.binding_dir())
        for _, document in documents:
            for binding in document.bindings:
                binding_expectations.append(
                    {
                        "scenario_id": binding.scenario.scenario_id,
                        "operations": [
                            {
                                "sequence": operation.sequence,
                                "source_id": operation.source_id,
                                "operation_id": operation.operation_id,
                                "method": operation.method,
                                "path": operation.path,
                                "case_id": operation.case_id,
                                "dataset_id": operation.dataset_id,
                                "assertions": [item.model_dump(mode="json") for item in operation.assertions],
                                "extracts": [item.model_dump(mode="json") for item in operation.extracts],
                                "database_assertions": [
                                    item.model_dump(mode="json") for item in operation.database_assertions
                                ],
                                "database_mutations": [
                                    item.model_dump(mode="json") for item in operation.database_mutations
                                ],
                                "effect": operation.effect.model_dump(mode="json") if operation.effect else None,
                            }
                            for operation in binding.operations
                        ],
                    }
                )
        payload["binding_expectations"] = binding_expectations
        payload["dataset_expectations"] = {
            dataset_id: dataset.get("expected_status_code")
            for dataset_id, dataset in sorted(load_datasets(workspace).items())
        }
    except Exception:
        return ""
    return _hash_json(payload)


def _load_state(path: Path) -> OrchestrationState:
    return OrchestrationState.model_validate(load_yaml(path))


def _save_state(state: OrchestrationState, workspace: WorkspaceConfig) -> None:
    state.updated_at = datetime.now(timezone.utc)
    dump_yaml(state_path(workspace), state.model_dump(mode="json"))
