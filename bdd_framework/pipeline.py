"""Authoritative application orchestration for the complete AI-BDD pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
from typing import Callable

from bdd_framework.artifact_cleanup import clean_generated_artifacts
from bdd_framework.artifact_config import (
    clean_before_run,
    design_feature_input_paths,
    openapi_input_paths,
    output_allure_report_dir,
    output_allure_results_dir,
    output_binding_dir,
    output_feature_dir,
)
from bdd_framework.execution_service import run_behave
from bdd_framework.feature_compiler import compile_bindings
from bdd_framework.generation_manifest import record_generated
from bdd_framework.openapi_generator import generate_from_openapi
from bdd_framework.report_service import generate_quality_reports
from bdd_framework.scenario_binding import generate_bindings
from bdd_framework.workspace_config import WorkspaceConfigError, load_workspace_config, validate_workspace_inputs


@dataclass(frozen=True)
class PipelineResult:
    feature_paths: tuple[Path, ...]
    report_paths: tuple[Path, ...]
    behave_exit_code: int
    allure_report: Path | None


def run_pipeline(
    *,
    clean: bool | None = None,
    tags: str | None = None,
    emit: Callable[[str], None] | None = None,
) -> PipelineResult:
    """Run preflight, generation, binding, compilation, execution, and reporting."""
    config = load_workspace_config()
    errors = validate_workspace_inputs(config)
    if errors:
        raise WorkspaceConfigError("外置工作区预检失败：\n- " + "\n- ".join(errors))
    if not _has_openapi_documents():
        raise WorkspaceConfigError("未发现 OpenAPI 输入文档，无法建立业务场景 Binding")
    if not _has_design_features():
        raise WorkspaceConfigError(f"未发现已评审设计态业务 Gherkin：{design_feature_input_paths()}")

    should_clean = clean_before_run() if clean is None else clean
    if should_clean:
        clean_generated_artifacts(emit=emit)

    generated = generate_from_openapi()
    bindings = generate_bindings(design_feature_input_paths(), output_binding_dir())
    if emit:
        emit(f"generated cases/datasets: {len(generated)}")
        emit(f"generated bindings: {len(bindings)}")
    fail_on_unresolved = bool(config.behavior("fail_on_unresolved_binding", True))
    compilation = compile_bindings(
        output_binding_dir(),
        output_feature_dir(),
        fail_on_unresolved=fail_on_unresolved,
    )

    dry_run = run_behave(tags=tags, allure=False, dry_run=True)
    if dry_run.exit_code:
        return PipelineResult(tuple(compilation.feature_paths), (), dry_run.exit_code, None)
    execution = run_behave(tags=tags, allure=True, formatter="pretty")
    reports = generate_quality_reports()
    allure_report = _generate_allure_html(emit)
    return PipelineResult(
        tuple(compilation.feature_paths),
        tuple(reports),
        execution.exit_code,
        allure_report,
    )


def _generate_allure_html(emit: Callable[[str], None] | None) -> Path | None:
    executable = shutil.which("allure")
    results = output_allure_results_dir()
    if not executable or not results.exists():
        if emit:
            emit(f"allure CLI 未安装，已保留结果目录：{results}")
        return None
    output = output_allure_report_dir()
    completed = subprocess.run(
        [executable, "generate", str(results), "-o", str(output), "--clean"],
        cwd=load_workspace_config().runtime_root,
        check=False,
    )
    if completed.returncode:
        raise subprocess.CalledProcessError(completed.returncode, completed.args)
    if output.exists():
        record_generated([output], "allure_report")
        return output
    return None


def _has_openapi_documents() -> bool:
    return any(
        source.is_file() and source.suffix.lower() in {".yaml", ".yml", ".json"}
        or source.is_dir()
        and any(
            item.is_file() and item.suffix.lower() in {".yaml", ".yml", ".json"}
            for item in source.rglob("*")
        )
        for source in openapi_input_paths()
    )


def _has_design_features() -> bool:
    return any(
        source.is_file() and source.suffix.lower() == ".feature"
        or source.is_dir() and any(source.rglob("*.feature"))
        for source in design_feature_input_paths()
    )
