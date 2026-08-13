"""Application service for generating the complete quality report set."""

from __future__ import annotations

from pathlib import Path

from bdd_framework.binding.quality import build_binding_trace_rows, build_candidate_debug_rows
from bdd_framework.domain import ArtifactNames, ExecutionSummary, LatestExecutionPointer, LatestRunManifest
from bdd_framework.infrastructure.manifest import record_generated
from bdd_framework.openapi.index import build_operation_index
from bdd_framework.reporting.quality import (
    write_coverage_summary,
    write_execution_report_md,
    write_failed_cases_md,
    write_trace_matrix_csv,
    write_unified_report,
)
from bdd_framework.config.workspace import WorkspaceConfig, ensure_within, load_workspace_config
from bdd_framework.infrastructure.yaml import dump_yaml, load_yaml
from bdd_framework.infrastructure.workspace_lock import workspace_lock


def generate_quality_reports(
    workspace: WorkspaceConfig | None = None,
    *,
    execution_summary_path: Path | None = None,
    run_id: str | None = None,
) -> list[Path]:
    """Generate all binding, execution, coverage, and unified reports."""
    config = workspace or load_workspace_config()
    with workspace_lock(config, "report"):
        return _generate_quality_reports_unlocked(
            config,
            execution_summary_path=execution_summary_path,
            run_id=run_id,
        )


def _generate_quality_reports_unlocked(
    config: WorkspaceConfig,
    *,
    execution_summary_path: Path | None,
    run_id: str | None,
) -> list[Path]:
    selected_run_id, selected_summary = _select_execution(
        config,
        execution_summary_path=execution_summary_path,
        run_id=run_id,
    )
    summary = ensure_within(selected_summary, (config.runtime_root,))
    if not summary.is_file():
        raise FileNotFoundError(f"未发现 Execution summary：{summary}")
    validate_execution_evidence(config, summary, selected_run_id)
    quality = config.run_quality_report_dir(selected_run_id)
    rows = build_binding_trace_rows(config.binding_dir(), summary)
    debug = build_candidate_debug_rows(config.binding_dir())
    operations = build_operation_index(workspace=config)
    paths = [
        write_trace_matrix_csv(debug, quality / ArtifactNames.CANDIDATE_MATRIX),
        write_trace_matrix_csv(rows, quality / ArtifactNames.TRACE_MATRIX),
        write_coverage_summary(rows, quality / ArtifactNames.COVERAGE_SUMMARY, workspace=config),
        write_execution_report_md(rows, quality / ArtifactNames.HUMAN_REPORT, workspace=config),
        write_failed_cases_md(rows, quality / ArtifactNames.FAILED_CASES, workspace=config),
        write_unified_report(rows, operations, quality / ArtifactNames.UNIFIED_REPORT, workspace=config),
    ]
    record_generated(paths, "quality_report", cleanup=False, workspace=config)
    latest = config.latest_run_manifest_path()
    dump_yaml(
        latest,
        LatestRunManifest(
            run_id=selected_run_id,
            execution_summary=str(summary),
            project_name=config.model.workspace.project_name,
            requirement_name=config.model.workspace.requirement_name,
            environment=_environment_snapshot(config),
            report_dir=str(quality),
            reports=[str(path) for path in paths],
        ).model_dump(mode="json"),
    )
    record_generated([latest], "latest_run_manifest", workspace=config)
    return paths


def validate_execution_evidence(
    config: WorkspaceConfig,
    summary_path: Path,
    run_id: str,
) -> ExecutionSummary:
    """Reject stale, cross-run, or cross-environment evidence before writing reports."""
    summary = ExecutionSummary.model_validate(load_yaml(summary_path))
    if summary.run_id != run_id:
        raise ValueError("Execution summary.run_id 与指定 run_id 不一致")
    if any(item.run_id != run_id for item in summary.executions):
        raise ValueError("Execution summary 包含其他 run_id 的记录")
    if summary.project_name != config.model.workspace.project_name:
        raise ValueError("Execution summary.project_name 与当前 workspace 不一致")
    if summary.requirement_name != config.model.workspace.requirement_name:
        raise ValueError("Execution summary.requirement_name 与当前 workspace 不一致")
    if summary.environment != _environment_snapshot(config):
        raise ValueError("Execution summary.environment 与当前执行环境不一致")
    return summary


def _environment_snapshot(config: WorkspaceConfig) -> dict[str, str]:
    environment = config.model.environment
    return {"name": environment.name, "kind": environment.kind, "base_url": environment.base_url}


def _select_execution(
    config: WorkspaceConfig,
    *,
    execution_summary_path: Path | None,
    run_id: str | None,
) -> tuple[str, Path]:
    if execution_summary_path is not None:
        if not run_id:
            raise ValueError("显式 execution_summary_path 必须同时提供 run_id")
        return run_id, execution_summary_path
    if run_id:
        return run_id, config.run_evidence_dir(run_id) / ArtifactNames.EXECUTION_SUMMARY
    manifest = config.latest_execution_manifest_path()
    if not manifest.is_file():
        raise FileNotFoundError("尚无最新执行指针；请先执行 ai pipeline，或为 report 指定 --run-id")
    pointer = LatestExecutionPointer.model_validate(load_yaml(manifest))
    return pointer.run_id, Path(pointer.execution_summary)
