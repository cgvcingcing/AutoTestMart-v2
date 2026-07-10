"""Resolve all runtime paths from the explicit external workspace config."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bdd_framework.workspace_config import load_workspace_config


def artifact_config() -> dict[str, Any]:
    """Return the validated raw workspace configuration."""
    return load_workspace_config().raw


def external_output_root() -> Path:
    """Return the external generated-artifact root."""
    return load_workspace_config().generated_root


def clean_before_run() -> bool:
    """Return whether generated artifacts should be cleaned before a pipeline run."""
    return bool(load_workspace_config().behavior("clean_before_run", True))


def openapi_input_paths() -> list[Path]:
    """Return configured external OpenAPI files or directories."""
    return load_workspace_config().input_paths("openapi")


def raw_requirement_input_paths() -> list[Path]:
    return load_workspace_config().input_paths("raw_requirements")


def normalized_prd_input_paths() -> list[Path]:
    return load_workspace_config().input_paths("normalized_prd")


def output_clarification_dir() -> Path:
    return load_workspace_config().generated_path("clarification", "clarification")


def output_normalized_prd_dir() -> Path:
    return load_workspace_config().generated_path("normalized_prd", "normalized-prd")


def output_design_feature_dir() -> Path:
    return load_workspace_config().generated_path("bdd_design", "bdd-design")


def output_binding_dir() -> Path:
    return load_workspace_config().generated_path("bindings", "bindings")


def output_feature_dir() -> Path:
    return load_workspace_config().generated_path("executable_features", "executable-features")


def output_case_dir() -> Path:
    return load_workspace_config().generated_path("cases", "cases")


def output_dataset_dir() -> Path:
    return load_workspace_config().generated_path("datasets", "datasets")


def output_runtime_dir() -> Path:
    return load_workspace_config().runtime_root


def output_report_dir() -> Path:
    return load_workspace_config().report_root


def output_quality_report_dir() -> Path:
    return load_workspace_config().quality_report_dir()


def output_allure_results_dir() -> Path:
    return load_workspace_config().allure_results_dir()


def output_allure_report_dir() -> Path:
    return load_workspace_config().allure_report_dir()


def generation_manifest_path() -> Path:
    return load_workspace_config().generated_root / "generation-manifest.yaml"
