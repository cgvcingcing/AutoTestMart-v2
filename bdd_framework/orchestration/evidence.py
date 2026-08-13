"""G9 run-evidence completeness verification for the orchestration layer."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from bdd_framework.application.report_service import validate_execution_evidence
from bdd_framework.bdd.examples import expand_for_examples, find_placeholders
from bdd_framework.binding.repository import load_binding_documents
from bdd_framework.config.redaction import contains_unredacted_sensitive_data
from bdd_framework.config.workspace import WorkspaceConfig
from bdd_framework.domain import ArtifactNames, BindingStatus, ScenarioScope
from bdd_framework.infrastructure.yaml import load_yaml
from bdd_framework.orchestration.models import OrchestrationState


# Report files that must all be present for G9 to pass.
G9_REPORT_NAMES = (
    ArtifactNames.CANDIDATE_MATRIX,
    ArtifactNames.TRACE_MATRIX,
    ArtifactNames.COVERAGE_SUMMARY,
    ArtifactNames.HUMAN_REPORT,
    ArtifactNames.FAILED_CASES,
    ArtifactNames.UNIFIED_REPORT,
)


def check_g9_from_pipeline(
    workspace: WorkspaceConfig,
    *,
    run_id: str | None,
    execution_summary_path: Path | None,
    report_paths: Iterable[Path],
    tags: str | None,
) -> tuple[bool, str]:
    """Top-level G9 check called right after a pipeline run completes."""
    if tags:
        return False, "使用 --tags 的部分执行不能通过完整闭环 G9"
    if not run_id or execution_summary_path is None:
        return False, "缺少 run_id 或 Execution summary 路径"
    return check_g9_run_evidence(
        workspace,
        run_id=run_id,
        summary_path=execution_summary_path,
        report_paths=report_paths,
    )


def check_g9_run_evidence(
    workspace: WorkspaceConfig,
    *,
    run_id: str,
    summary_path: Path,
    report_paths: Iterable[Path],
) -> tuple[bool, str]:
    """Verify that one run's evidence set fully satisfies the G9 completeness contract."""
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

    expected = build_expected_execution_keys(workspace)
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
    expected_reports = {report_dir / name for name in G9_REPORT_NAMES}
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
        from bdd_framework.domain import LatestRunManifest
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


def g9_evidence_hash(
    workspace: WorkspaceConfig,
    *,
    summary_path: Path,
    report_paths: Iterable[Path],
) -> str:
    """Stable hash covering all files that constitute a G9-passing run evidence set."""
    from bdd_framework.orchestration.refresh import hash_paths
    return hash_paths(
        [
            summary_path,
            *report_paths,
            workspace.latest_run_manifest_path(),
            workspace.run_evidence_dir(load_yaml(summary_path)["run_id"]) / ArtifactNames.PERFORMANCE_SUMMARY,
        ]
    )


def revalidate_passed_g9(state: OrchestrationState, workspace: WorkspaceConfig) -> None:
    """Re-check a previously passed G9: completeness first, then content-hash tamper detection."""
    from bdd_framework.orchestration.models import GateStatus, HistoryEvent, GateRecord
    gate = state.gates["G9"]
    if gate.status != GateStatus.PASSED:
        return
    run_id = state.last_run_id
    if not run_id:
        gate.status = GateStatus.BLOCKED
        gate.summary = "已通过的 G9 缺少 last_run_id"
        gate.evidence_hash = ""
        state.history.append(
            HistoryEvent(event="g9_evidence_invalidated", detail="已通过的 G9 缺少 last_run_id")
        )
        return
    summary_path = workspace.run_evidence_dir(run_id) / ArtifactNames.EXECUTION_SUMMARY
    report_dir = workspace.run_quality_report_dir(run_id)
    report_paths = tuple(report_dir / name for name in G9_REPORT_NAMES)
    complete, summary = check_g9_run_evidence(
        workspace,
        run_id=run_id,
        summary_path=summary_path,
        report_paths=report_paths,
    )
    if complete:
        current_hash = g9_evidence_hash(
            workspace,
            summary_path=summary_path,
            report_paths=report_paths,
        )
        if gate.evidence_hash and gate.evidence_hash != current_hash:
            summary = "Execution summary、latest-run 或质量报告内容指纹发生变化"
        else:
            gate.evidence_hash = current_hash
            return
    gate.status = GateStatus.BLOCKED
    gate.summary = f"已通过的 G9 证据失效：{summary}"
    gate.evidence_hash = ""
    gate.evidence = [str(summary_path), *(str(path) for path in report_paths)]
    state.history.append(HistoryEvent(event="g9_evidence_invalidated", detail=summary))


def build_expected_execution_keys(
    workspace: WorkspaceConfig,
) -> set[tuple[str, int, str, str, str | None]]:
    """Derive the full set of (instance_id, seq, identity_key, case_id, dataset_id) tuples
    that a complete run must cover."""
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
