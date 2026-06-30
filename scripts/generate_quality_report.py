"""Generate Scenario-API trace matrix and quality coverage summary."""

import sys
from pathlib import Path

PROJECT_ROOT_BOOTSTRAP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT_BOOTSTRAP))

from bdd_framework.artifact_config import output_feature_dir, output_quality_report_dir
from bdd_framework.paths import OPENAPI_DIR
from bdd_framework.quality_report import merge_execution_summary, write_coverage_summary, write_trace_matrix_csv
from bdd_framework.trace_matrix import build_trace_matrix


def main() -> None:
    quality_report_dir = output_quality_report_dir()
    rows = build_trace_matrix(output_feature_dir(), OPENAPI_DIR)
    rows = merge_execution_summary(rows, quality_report_dir / "behave_execution_summary.yaml")
    csv_path = write_trace_matrix_csv(rows, quality_report_dir / "scenario_api_trace_matrix.csv")
    summary_path = write_coverage_summary(rows, quality_report_dir / "coverage_summary.md")
    print(f"trace rows: {len(rows)}")
    print(f"trace matrix: {csv_path}")
    print(f"coverage summary: {summary_path}")


if __name__ == "__main__":
    main()
