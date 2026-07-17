"""Clean generated AI-BDD artifacts and runtime outputs."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from bdd_framework.artifact_config import external_output_root

RUNTIME_DIRS = [
    "reports/allure-results",
    "reports/allure-report",
]

RUNTIME_FILES = [
    "reports/quality_coverage/behave_execution_summary.yaml",
    "reports/quality_coverage/coverage_summary.md",
    "reports/quality_coverage/scenario_api_trace_matrix.csv",
    "reports/quality_coverage/matcher_debug_matrix.csv",
    "reports/quality_coverage/human_execution_report.md",
    "reports/quality_coverage/failed_cases.md",
    "reports/quality_coverage/unified_quality_report.md",
]

KEEP_TEST_DATA_FILES = {
    "test_data/README.md",
    "test_data/env/real.yaml",
    "test_data/env/real.example.yaml",
}

TEST_DATA_ASSET_DIRS = [
    "test_data/cases",
    "test_data/datasets",
    "test_data/external_sources",
    "test_data/params",
]

GENERATED_FEATURE_DIRS = [
    "features/generated",
    "features/generated_openapi",
]

OPENAPI_SPEC_DIRS = [
    "api_specs/openapi",
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Clean generated AI-BDD artifacts and runtime outputs.")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be removed without deleting files.")
    args = parser.parse_args()

    root = external_output_root()
    if root is not None:
        removed = clean_path(root, args.dry_run)
        action = "would remove" if args.dry_run else "removed"
        print(f"{action} {removed} external output path(s)")
        return

    removed = 0
    for relative in RUNTIME_DIRS:
        removed += clean_path(PROJECT_ROOT / relative, args.dry_run)

    for relative in RUNTIME_FILES:
        removed += clean_path(PROJECT_ROOT / relative, args.dry_run)

    removed += clean_test_data_assets(args.dry_run)
    removed += clean_generated_features(args.dry_run)
    removed += clean_openapi_specs(args.dry_run)
    removed += clean_python_caches(args.dry_run)

    action = "would remove" if args.dry_run else "removed"
    print(f"{action} {removed} generated artifact path(s)")


def clean_path(path: Path, dry_run: bool) -> int:
    if not path.exists():
        return 0
    print(f"{'would remove' if dry_run else 'remove'}: {_display_path(path)}")
    if dry_run:
        return 1
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()
    return 1


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def clean_test_data_assets(dry_run: bool) -> int:
    count = 0
    for relative_dir in TEST_DATA_ASSET_DIRS:
        directory = PROJECT_ROOT / relative_dir
        if not directory.exists():
            continue
        for path in sorted(directory.rglob("*")):
            if path.is_dir():
                continue
            count += clean_asset_file(path, dry_run)
    return count


def clean_generated_features(dry_run: bool) -> int:
    count = 0
    for relative_dir in GENERATED_FEATURE_DIRS:
        directory = PROJECT_ROOT / relative_dir
        if not directory.exists():
            continue
        for path in sorted(directory.rglob("*.feature")):
            count += clean_asset_file(path, dry_run)
    return count


def clean_openapi_specs(dry_run: bool) -> int:
    count = 0
    for relative_dir in OPENAPI_SPEC_DIRS:
        directory = PROJECT_ROOT / relative_dir
        if not directory.exists():
            continue
        for path in sorted(directory.iterdir()):
            if path.is_file():
                count += clean_asset_file(path, dry_run)
    return count


def clean_asset_file(path: Path, dry_run: bool) -> int:
    relative = path.relative_to(PROJECT_ROOT).as_posix()
    if path.name == ".gitkeep" or relative in KEEP_TEST_DATA_FILES:
        return 0
    return clean_path(path, dry_run)


def clean_python_caches(dry_run: bool) -> int:
    count = 0
    for path in PROJECT_ROOT.rglob("__pycache__"):
        if "venv" in path.parts:
            continue
        count += clean_path(path, dry_run)
    for path in PROJECT_ROOT.rglob(".pytest_cache"):
        if "venv" in path.parts:
            continue
        count += clean_path(path, dry_run)
    return count


if __name__ == "__main__":
    main()
