"""Resolve external input/output artifact paths from real.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bdd_framework.env_loader import load_env
from bdd_framework.paths import CASE_DIR, DATASET_DIR, OPENAPI_DIR, PROJECT_ROOT, QUALITY_REPORT_DIR, REPORT_DIR


def artifact_config() -> dict[str, Any]:
    """Return artifact path configuration from env."""
    return load_env().get("artifact_paths", {}) or {}


def external_output_root() -> Path | None:
    """Return configured external output root, if any."""
    output = artifact_config().get("output", {}) or {}
    root = output.get("root")
    return Path(root).expanduser() if root else None


def clean_before_run() -> bool:
    """Return whether pipeline should clean output before running."""
    output = artifact_config().get("output", {}) or {}
    return bool(output.get("clean_before_run", True))


def openapi_input_paths() -> list[Path]:
    """Return configured OpenAPI input files/directories, or the project fallback."""
    input_config = artifact_config().get("input", {}) or {}
    configured = input_config.get("openapi")
    if not configured:
        return [OPENAPI_DIR]
    values = configured if isinstance(configured, list) else [configured]
    return [Path(value).expanduser() for value in values]


def output_path(key: str, project_default: Path) -> Path:
    """Resolve one output path by key under the configured output root."""
    root = external_output_root()
    if root is None:
        return project_default
    output = artifact_config().get("output", {}) or {}
    relative = output.get(key)
    if not relative:
        return root / project_default.relative_to(PROJECT_ROOT)
    path = Path(relative).expanduser()
    return path if path.is_absolute() else root / path


def output_feature_dir() -> Path:
    return output_path("features", PROJECT_ROOT / "features" / "generated_openapi")


def output_case_dir() -> Path:
    return output_path("cases", CASE_DIR)


def output_dataset_dir() -> Path:
    return output_path("datasets", DATASET_DIR)


def output_report_dir() -> Path:
    return output_path("reports", REPORT_DIR)


def output_quality_report_dir() -> Path:
    return output_report_dir() / QUALITY_REPORT_DIR.relative_to(REPORT_DIR)


def output_allure_results_dir() -> Path:
    return output_report_dir() / "allure-results"


def output_allure_report_dir() -> Path:
    return output_report_dir() / "allure-report"
