"""Resolve all runtime paths from the explicit external workspace config."""

from __future__ import annotations

from pathlib import Path
from bdd_framework.workspace_config import load_workspace_config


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


def design_feature_input_paths() -> list[Path]:
    """Return reviewed design-state Feature inputs from the external input root."""
    return load_workspace_config().input_paths("bdd_design")


def output_clarification_dir() -> Path:
    return load_workspace_config().generated_path("clarification", "clarification")


def output_normalized_prd_dir() -> Path:
    return load_workspace_config().generated_path("normalized_prd", "normalized-prd")


def output_design_feature_dir() -> Path:
    """Return the generated, unreviewed design Feature scaffold directory."""
    return load_workspace_config().generated_path("bdd_design_scaffold", "bdd-design-scaffold")


def output_binding_dir() -> Path:
    return load_workspace_config().generated_path("bindings", "bindings")


def output_feature_dir() -> Path:
    return load_workspace_config().generated_path("executable_features", "executable-features")


def output_case_dir() -> Path:
    return load_workspace_config().generated_path("cases", "cases")


def output_dataset_dir() -> Path:
    return load_workspace_config().generated_path("datasets", "datasets")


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


def transport_config() -> dict:
    return load_workspace_config().transport()


def redaction_config() -> dict:
    return load_workspace_config().redaction()


def matching_config() -> dict:
    return load_workspace_config().matching()


def classification_config() -> dict:
    return load_workspace_config().classification()


def ai_provider_config() -> dict:
    return load_workspace_config().ai()


def generation_policy() -> dict:
    return load_workspace_config().generation()


def database_configs() -> dict[str, dict]:
    """Return named database settings without resolving secrets."""
    return load_workspace_config().databases()


def database_query_input_paths() -> list[Path]:
    return load_workspace_config().database_query_paths()
