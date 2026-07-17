"""Generate Scenario-API trace matrix and quality coverage summary."""

import sys
from pathlib import Path

PROJECT_ROOT_BOOTSTRAP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT_BOOTSTRAP))

from bdd_framework.artifact_config import output_feature_dir, output_quality_report_dir
from bdd_framework.paths import OPENAPI_DIR
from bdd_framework.quality_report import (
    merge_execution_summary,
    normalize_rows,
    write_coverage_summary,
    write_execution_report_md,
    write_failed_cases_md,
    write_trace_matrix_csv,
)
from bdd_framework.trace_matrix import build_trace_matrix


def main() -> None:
    quality_report_dir = output_quality_report_dir()
    debug_rows = build_trace_matrix(output_feature_dir(), OPENAPI_DIR)
    debug_rows = merge_execution_summary(debug_rows, quality_report_dir / "behave_execution_summary.yaml")
    debug_rows = normalize_rows(debug_rows)
    rows = _primary_rows(debug_rows)

    debug_path = write_trace_matrix_csv(debug_rows, quality_report_dir / "matcher_debug_matrix.csv")
    csv_path = write_trace_matrix_csv(rows, quality_report_dir / "scenario_api_trace_matrix.csv")
    summary_path = write_coverage_summary(rows, quality_report_dir / "coverage_summary.md")
    execution_path = write_execution_report_md(rows, quality_report_dir / "human_execution_report.md")
    failed_path = write_failed_cases_md(rows, quality_report_dir / "failed_cases.md")
    print(f"trace rows: {len(rows)}")
    print(f"matcher debug matrix: {debug_path}")
    print(f"trace matrix: {csv_path}")
    print(f"coverage summary: {summary_path}")
    print(f"execution report: {execution_path}")
    print(f"failed cases: {failed_path}")


def _primary_rows(rows):
    """Keep the strongest operation match per scenario for the main report."""
    selected = {}
    for row in rows:
        key = (row.get("feature_file"), row.get("scenario_name"))
        if key not in selected:
            selected[key] = row
    return list(selected.values())


if __name__ == "__main__":
    main()
