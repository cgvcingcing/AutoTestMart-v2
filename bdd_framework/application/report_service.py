"""Application service for generating the complete quality report set."""

from __future__ import annotations

from pathlib import Path

from bdd_framework.binding.quality import build_binding_trace_rows, build_candidate_debug_rows
from bdd_framework.domain import ArtifactNames, LatestExecutionPointer, LatestRunManifest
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


def generate_quality_reports(
    workspace: WorkspaceConfig | None = None,
    *,
    execution_summary_path: Path | None = None,
    run_id: str | None = None,
    legacy: bool = False,
) -> list[Path]:
    """Generate all binding, execution, coverage, and unified reports."""
    config = workspace or load_workspace_config()
    selected_run_id, selected_summary = _select_execution(
        config,
        execution_summary_path=execution_summary_path,
        run_id=run_id,
        legacy=legacy,
    )
    summary = ensure_within(
        selected_summary,
        (config.runtime_root, config.report_root),
    )
    if not summary.is_file():
        raise FileNotFoundError(f"未发现 Execution summary：{summary}")
    quality = (
        config.run_quality_report_dir(selected_run_id)
        if selected_run_id
        else config.quality_report_dir()
    )
    rows = build_binding_trace_rows(config.binding_dir(), summary)
    debug = build_candidate_debug_rows(config.binding_dir())
    operations = build_operation_index(workspace=config)
    paths = [
        write_trace_matrix_csv(debug, quality / ArtifactNames.CANDIDATE_MATRIX),
        write_trace_matrix_csv(rows, quality / ArtifactNames.TRACE_MATRIX),
        write_coverage_summary(rows, quality / ArtifactNames.COVERAGE_SUMMARY),
        write_execution_report_md(rows, quality / ArtifactNames.HUMAN_REPORT),
        write_failed_cases_md(rows, quality / ArtifactNames.FAILED_CASES),
        write_unified_report(rows, operations, quality / ArtifactNames.UNIFIED_REPORT),
    ]
    record_generated(paths, "quality_report", cleanup=False, workspace=config)
    if selected_run_id:
        latest = config.latest_run_manifest_path()
        dump_yaml(
            latest,
            LatestRunManifest(
                run_id=selected_run_id,
                execution_summary=str(summary),
                report_dir=str(quality),
                reports=[str(path) for path in paths],
            ).model_dump(mode="json"),
        )
        record_generated([latest], "latest_run_manifest", workspace=config)
    return paths


def _select_execution(
    config: WorkspaceConfig,
    *,
    execution_summary_path: Path | None,
    run_id: str | None,
    legacy: bool,
) -> tuple[str | None, Path]:
    if execution_summary_path is not None:
        return run_id, execution_summary_path
    if run_id:
        return run_id, config.run_evidence_dir(run_id) / ArtifactNames.EXECUTION_SUMMARY
    if legacy:
        return None, config.quality_report_dir() / ArtifactNames.EXECUTION_SUMMARY
    manifest = config.latest_execution_manifest_path()
    if not manifest.is_file():
        raise FileNotFoundError("尚无最新执行指针；请先执行 run，或为 report 指定 --run-id")
    pointer = LatestExecutionPointer.model_validate(load_yaml(manifest))
    return pointer.run_id, Path(pointer.execution_summary)
