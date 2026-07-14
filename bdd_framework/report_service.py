"""Application service for generating the complete quality report set."""

from __future__ import annotations

from pathlib import Path

from bdd_framework.artifact_config import output_binding_dir, output_quality_report_dir
from bdd_framework.binding_quality import build_binding_trace_rows, build_candidate_debug_rows
from bdd_framework.domain import ArtifactNames
from bdd_framework.generation_manifest import record_generated
from bdd_framework.openapi_index import build_operation_index
from bdd_framework.quality_report import (
    write_coverage_summary,
    write_execution_report_md,
    write_failed_cases_md,
    write_trace_matrix_csv,
    write_unified_report,
)


def generate_quality_reports() -> list[Path]:
    """Generate all binding, execution, coverage, and unified reports."""
    quality = output_quality_report_dir()
    rows = build_binding_trace_rows(output_binding_dir(), quality / ArtifactNames.EXECUTION_SUMMARY)
    debug = build_candidate_debug_rows(output_binding_dir())
    operations = build_operation_index()
    paths = [
        write_trace_matrix_csv(debug, quality / ArtifactNames.CANDIDATE_MATRIX),
        write_trace_matrix_csv(rows, quality / ArtifactNames.TRACE_MATRIX),
        write_coverage_summary(rows, quality / ArtifactNames.COVERAGE_SUMMARY),
        write_execution_report_md(rows, quality / ArtifactNames.HUMAN_REPORT),
        write_failed_cases_md(rows, quality / ArtifactNames.FAILED_CASES),
        write_unified_report(rows, operations, quality / ArtifactNames.UNIFIED_REPORT),
    ]
    record_generated(paths, "quality_report")
    return paths
