"""Generate authoritative Binding-based quality trace and execution reports."""

import argparse
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from bdd_framework.artifact_config import output_binding_dir, output_quality_report_dir
from bdd_framework.binding_quality import build_binding_trace_rows, build_candidate_debug_rows
from bdd_framework.generation_manifest import record_generated
from bdd_framework.quality_report import (
    write_coverage_summary,
    write_execution_report_md,
    write_failed_cases_md,
    write_trace_matrix_csv,
)
from bdd_framework.workspace_config import configure_workspace


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Binding-based AI-BDD quality reports.")
    parser.add_argument("--config", help="Absolute path to the external workspace config.")
    parser.add_argument("--project-fixtures", action="store_true", help="Use repository fixtures explicitly.")
    args = parser.parse_args()
    configure_workspace(args.config, project_fixtures=args.project_fixtures)

    quality_dir = output_quality_report_dir()
    rows = build_binding_trace_rows(output_binding_dir(), quality_dir / "behave_execution_summary.yaml")
    debug_rows = build_candidate_debug_rows(output_binding_dir())
    paths = [
        write_trace_matrix_csv(debug_rows, quality_dir / "binding_candidate_debug_matrix.csv"),
        write_trace_matrix_csv(rows, quality_dir / "requirement_execution_trace_matrix.csv"),
        write_coverage_summary(rows, quality_dir / "coverage_summary.md"),
        write_execution_report_md(rows, quality_dir / "human_execution_report.md"),
        write_failed_cases_md(rows, quality_dir / "failed_cases.md"),
    ]
    record_generated(paths, "quality_report")
    print(f"trace rows: {len(rows)}")
    for path in paths:
        print(f"report: {path}")


if __name__ == "__main__":
    main()
