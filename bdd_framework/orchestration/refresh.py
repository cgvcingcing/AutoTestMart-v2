"""Gate state machine: hash computation, invalidation, and derived gate refresh."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter
from typing import Iterable

from bdd_framework.bdd.examples import expand_for_examples, find_placeholders
from bdd_framework.binding.repository import load_binding_documents
from bdd_framework.config.workspace import (
    WorkspaceConfig,
    ensure_within,
    validate_workspace_inputs,
)
from bdd_framework.domain import ArtifactNames, BindingStatus, ScenarioScope
from bdd_framework.infrastructure.yaml import load_yaml
from bdd_framework.openapi.index import build_operation_index, operations_require_authentication
from bdd_framework.orchestration.models import GateStatus, GateRecord, HistoryEvent, OrchestrationState
from bdd_framework.runtime.cases import load_cases, load_datasets


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def refresh_state(
    state: OrchestrationState,
    workspace: WorkspaceConfig,
    *,
    openapi_operations=None,
) -> None:
    """Recompute all derived gate statuses and update state in-place."""
    from bdd_framework.orchestration.evidence import revalidate_passed_g9

    refresh_started = perf_counter()
    current_hashes = {
        "identity": workspace_identity_hash(workspace),
        "requirements": hash_paths(workspace.requirement_evidence_files()),
        "openapi": hash_paths(workspace.openapi_inputs()),
        "design": hash_paths(workspace.design_feature_inputs()),
        "bindings": hash_paths([workspace.binding_dir()]),
        "data": hash_paths([
            workspace.case_dir(),
            workspace.dataset_dir(),
            *workspace.generated_data_inputs(),
        ]),
        "environment": environment_hash(workspace),
    }
    try:
        binding_documents = load_binding_documents(workspace.binding_dir())
        binding_load_error: Exception | None = None
    except Exception as exc:
        binding_documents = []
        binding_load_error = exc
    side_effects = side_effect_snapshot(
        workspace,
        documents=binding_documents,
        load_error=binding_load_error,
    )
    current_hashes["side_effects"] = hash_json(side_effects)
    previous_environment_hash = state.input_hashes.get("environment", "")
    state.input_hashes = current_hashes
    state.max_failure_iterations = workspace.orchestration()["max_failure_iterations"]
    _invalidate_changed_approval(state, "G1", current_hashes["requirements"], ("G2", "G3", "G4", "G5", "G7", "G9"))
    _invalidate_changed_approval(state, "G2", current_hashes["design"], ("G3", "G4", "G5", "G7", "G9"))
    if state.gates["G4"].status == GateStatus.APPROVED:
        current_expectation_hash = expectation_hash(
            workspace,
            documents=binding_documents,
            load_error=binding_load_error,
        )
        if state.gates["G7"].evidence_hash != current_expectation_hash:
            reset_gate(state.gates["G4"], "业务预期发生变化，测试数据证据必须重新评审")
            reset_gate(state.gates["G7"], "禁止静默修改业务预期；必须通过 G4 重新确认")
            state.history.append(
                HistoryEvent(event="expectation_lock_invalidated", detail="设计、断言或期望状态指纹发生变化")
            )
    _invalidate_changed_approval(state, "G4", current_hashes["data"], ("G5", "G9"))
    _invalidate_changed_approval(state, "G6", current_hashes["side_effects"], ("G5", "G9"))
    if previous_environment_hash and previous_environment_hash != current_hashes["environment"]:
        for gate_id in ("G4", "G5", "G6", "G9"):
            reset_gate(state.gates[gate_id], "执行环境变化，必须针对新环境重新确认")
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
        set_gate(state, "G0", GateStatus.BLOCKED, "；".join(input_errors))
    else:
        set_gate(state, "G0", GateStatus.PASSED, "需求材料和 OpenAPI 输入均存在")

    if state.execution_approval and (
        state.execution_approval.fingerprint != execution_approval_fingerprint(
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
                reset_gate(state.gates[gate_id], summary if gate_id == "G3" else "上游 G3 资产版本失效")
            state.history.append(
                HistoryEvent(
                    event="prepared_assets_invalidated",
                    detail="OpenAPI 或设计输入发生变化，必须重新执行 ai prepare",
                )
            )
        binding_status, binding_summary, binding_evidence = GateStatus.PENDING, summary, []
    else:
        binding_status, binding_summary, binding_evidence = binding_readiness(
            workspace,
            documents=binding_documents,
            load_error=binding_load_error,
        )
    previous_binding_hash = state.gates["G3"].evidence_hash
    current_binding_hash = current_hashes["bindings"]
    if previous_binding_hash and previous_binding_hash != current_binding_hash:
        for gate_id in ("G4", "G5", "G6", "G7", "G9"):
            reset_gate(state.gates[gate_id], "Binding 受评审内容变化，必须重新完成人工门禁")
        state.history.append(
            HistoryEvent(event="binding_review_invalidated", detail="confirmed Binding 内容指纹发生变化")
        )
    set_gate(state, "G3", binding_status, binding_summary, binding_evidence)
    if binding_status == GateStatus.PASSED:
        state.gates["G3"].evidence_hash = current_binding_hash

    if not side_effects:
        set_gate(state, "G6", GateStatus.NOT_APPLICABLE, "未发现 HTTP 或数据库写副作用")
    elif state.gates["G6"].status != GateStatus.APPROVED:
        labels = [str(item["identity"]) for item in side_effects]
        set_gate(state, "G6", GateStatus.PENDING, f"等待人工授权副作用：{', '.join(labels)}")

    if not (state.retry_analysis_required and state.failure_iterations >= state.max_failure_iterations):
        set_gate(
            state, "G8", GateStatus.PASSED,
            f"失败修正 {state.failure_iterations}/{state.max_failure_iterations}",
        )
    else:
        set_gate(
            state, "G8", GateStatus.BLOCKED,
            f"失败迭代已超过上限 {state.max_failure_iterations}",
        )
    revalidate_passed_g9(state, workspace)
    state.last_refresh_duration_ms = round((perf_counter() - refresh_started) * 1000, 3)


# ---------------------------------------------------------------------------
# Gate readiness helpers
# ---------------------------------------------------------------------------

def binding_readiness(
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


def data_readiness(workspace: WorkspaceConfig) -> tuple[bool, str, list[str]]:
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
                        _validate_generated_evidence(issues, f"Case {case_id}", case, workspace)
                    dataset_id = resolved_operation.get("dataset_id")
                    if dataset_id:
                        dataset = datasets.get(str(dataset_id))
                        if dataset is None:
                            issues.append(f"缺少 Dataset：{dataset_id}")
                        elif dataset.get("unresolved_fields"):
                            issues.append(f"Dataset {dataset_id} 未解决：{dataset['unresolved_fields']}")
                        else:
                            _append_missing_evidence(issues, f"Dataset {dataset_id}", dataset)
                            _validate_generated_evidence(issues, f"Dataset {dataset_id}", dataset, workspace)
    for directory in (workspace.case_dir(), workspace.dataset_dir()):
        if directory.exists():
            evidence.update(str(path) for path in directory.rglob("*.yaml"))
    return not issues, "；".join(issues) if issues else "已引用测试数据均有明确证据且无 unresolved_fields", sorted(evidence)


def side_effect_snapshot(
    workspace: WorkspaceConfig,
    *,
    documents=None,
    load_error: Exception | None = None,
) -> list[dict[str, object]]:
    effects: list[dict[str, object]] = []
    for instance_name, config in sorted(workspace.databases().items()):
        for database_name, grant in sorted(dict(config.get("access", {})).items()):
            permissions = sorted(
                {str(item) for item in grant.get("permissions", [])} & {"insert", "update", "delete"}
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


# ---------------------------------------------------------------------------
# Hash helpers
# ---------------------------------------------------------------------------

def hash_paths(paths: Iterable[Path]) -> str:
    digest = sha256()
    for path in sorted(set(paths)):
        if path.is_file():
            digest.update(path.read_bytes())
        elif path.is_dir():
            for child in sorted(path.rglob("*")):
                if child.is_file():
                    digest.update(child.read_bytes())
    return digest.hexdigest()


def hash_json(value: object) -> str:
    return sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def environment_hash(workspace: WorkspaceConfig) -> str:
    environment = workspace.model.environment
    return hash_json({
        "name": environment.name,
        "kind": environment.kind,
        "base_url": environment.base_url,
    })


def workspace_identity_hash(workspace: WorkspaceConfig) -> str:
    return hash_json({
        "project_name": workspace.model.workspace.project_name,
        "requirement_name": workspace.model.workspace.requirement_name,
    })


def execution_approval_fingerprint(
    state: OrchestrationState,
    *,
    tags: str | None,
    allure: bool,
) -> str:
    return hash_json({
        "inputs": {
            key: state.input_hashes.get(key, "")
            for key in (
                "identity", "requirements", "openapi", "design",
                "bindings", "data", "environment", "side_effects",
            )
        },
        "execution": {"tags": tags, "allure": allure},
    })


def expectation_hash(
    workspace: WorkspaceConfig,
    *,
    documents=None,
    load_error: Exception | None = None,
) -> str:
    """Hash business expectations while excluding ordinary request-data corrections."""
    payload: dict[str, object] = {
        "design_hash": hash_paths(workspace.design_feature_inputs()),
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
                binding_expectations.append({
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
                })
        payload["binding_expectations"] = binding_expectations
        payload["dataset_expectations"] = {
            dataset_id: dataset.get("expected_status_code")
            for dataset_id, dataset in sorted(load_datasets(workspace).items())
        }
    except Exception:
        return ""
    return hash_json(payload)


# ---------------------------------------------------------------------------
# Gate state mutation helpers (used by both refresh and service)
# ---------------------------------------------------------------------------

def set_gate(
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


def reset_gate(gate: GateRecord, summary: str) -> None:
    gate.status = GateStatus.PENDING
    gate.summary = summary


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _evidence_paths(workspace: WorkspaceConfig, key: str) -> list[str]:
    if key == "requirements":
        return sorted(str(path) for path in workspace.requirement_evidence_files())
    if key == "design":
        return sorted(str(path) for path in workspace.design_feature_inputs())
    return []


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


def _validate_generated_evidence(
    issues: list[str],
    label: str,
    asset: dict,
    workspace: WorkspaceConfig,
) -> None:
    """generated_data 证据必须指向受控造数目录内真实存在的 spec 或锚定文件。"""
    entries = [
        item
        for item in asset.get("evidence", []) or []
        if isinstance(item, dict) and item.get("source_type") == "generated_data"
    ]
    if not entries:
        return
    controlled_roots = workspace.generated_data_inputs()
    if not controlled_roots:
        issues.append(f"{label} 存在 generated_data 证据但未配置 inputs.generated_data")
        return
    for item in entries:
        source_ref = str(item.get("source_ref", ""))
        ref_path = source_ref.split("#", 1)[0]
        if not ref_path:
            issues.append(f"{label} generated_data 证据 {item.get('field')} 缺少来源文件")
            continue
        try:
            resolved = ensure_within(workspace.input_root / ref_path, tuple(controlled_roots))
        except Exception:
            issues.append(f"{label} generated_data 证据 {item.get('field')} 来源不在受控造数目录内：{source_ref}")
            continue
        if not resolved.is_file():
            issues.append(f"{label} generated_data 证据 {item.get('field')} 来源不存在：{source_ref}")


def _invalidate_changed_approval(
    state: OrchestrationState,
    gate_id: str,
    current_hash: str,
    downstream: tuple[str, ...],
) -> None:
    gate = state.gates[gate_id]
    if gate.status != GateStatus.APPROVED or gate.evidence_hash == current_hash:
        return
    reset_gate(gate, "证据已变更，必须重新人工确认")
    for downstream_id in downstream:
        target = state.gates[downstream_id]
        if downstream_id == "G6" and target.status == GateStatus.NOT_APPLICABLE:
            continue
        reset_gate(target, f"上游 {gate_id} 证据变更后失效")
    state.history.append(HistoryEvent(event="approval_invalidated", detail=f"{gate_id} 证据指纹发生变化"))
