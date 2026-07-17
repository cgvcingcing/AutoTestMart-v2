"""Authoritative application orchestration for the complete AI-BDD pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
from typing import Callable

from bdd_framework.application.cleanup import clean_generated_artifacts
from bdd_framework.application.execution_service import run_behave
from bdd_framework.bdd.compiler import compile_bindings
from bdd_framework.infrastructure.manifest import record_generated
from bdd_framework.openapi.generator import generate_from_openapi
from bdd_framework.application.report_service import generate_quality_reports
from bdd_framework.binding.generator import generate_bindings
from bdd_framework.config.workspace import (
    WorkspaceConfig,
    WorkspaceConfigError,
    load_workspace_config,
    validate_workspace_inputs,
)


@dataclass(frozen=True)
class PipelineResult:
    feature_paths: tuple[Path, ...]
    report_paths: tuple[Path, ...]
    behave_exit_code: int
    allure_report: Path | None
    run_id: str = ""
    execution_summary_path: Path | None = None


def run_pipeline(
    *,
    clean: bool | None = None,
    tags: str | None = None,
    allure: bool = False,
    emit: Callable[[str], None] | None = None,
    workspace: WorkspaceConfig | None = None,
    generate_assets: bool = True,
) -> PipelineResult:
    """Run preflight, generation, binding, compilation, execution, and reporting."""
    config = workspace or load_workspace_config()
    errors = validate_workspace_inputs(config)
    if errors:
        raise WorkspaceConfigError("外置工作区预检失败：\n- " + "\n- ".join(errors))
    if not _has_openapi_documents(config):
        raise WorkspaceConfigError("未发现 OpenAPI 输入文档，无法建立业务场景 Binding")
    if not _has_design_features(config):
        raise WorkspaceConfigError(
            f"未发现已评审设计态业务 Gherkin：{config.design_feature_inputs()}"
        )

    should_clean = bool(config.behavior("clean_before_run", True)) if clean is None else clean
    if should_clean:
        clean_generated_artifacts(emit=emit, workspace=config)

    generated = generate_from_openapi(workspace=config) if generate_assets else []
    bindings = (
        generate_bindings(
            config.design_feature_inputs(),
            config.binding_dir(),
            workspace=config,
        )
        if generate_assets
        else []
    )
    if emit:
        action = "generated" if generate_assets else "reused reviewed"
        emit(f"{action} cases/datasets: {len(generated) if generate_assets else 'existing'}")
        emit(
            f"{'generated' if generate_assets else 'reused reviewed'} bindings: "
            f"{len(bindings) if generate_assets else 'existing'}"
        )
    fail_on_unresolved = bool(config.behavior("fail_on_unresolved_binding", True))
    compilation = compile_bindings(
        config.binding_dir(),
        config.executable_feature_dir(),
        fail_on_unresolved=fail_on_unresolved,
        workspace=config,
    )

    dry_run = run_behave(tags=tags, allure=False, dry_run=True, workspace=config)
    if dry_run.exit_code:
        return PipelineResult(tuple(compilation.feature_paths), (), dry_run.exit_code, None)
    execution = run_behave(
        tags=tags,
        allure=allure,
        formatter="pretty",
        workspace=config,
    )
    run_id = getattr(execution, "run_id", "")
    reports = generate_quality_reports(
        config,
        execution_summary_path=getattr(execution, "execution_summary_path", None),
        run_id=run_id or None,
    )
    allure_report = _generate_allure_html(config, run_id, emit) if allure else None
    return PipelineResult(
        tuple(compilation.feature_paths),
        tuple(reports),
        execution.exit_code,
        allure_report,
        run_id,
        getattr(execution, "execution_summary_path", None),
    )


def _generate_allure_html(
    config: WorkspaceConfig,
    run_id: str,
    emit: Callable[[str], None] | None,
) -> Path | None:
    executable = shutil.which("allure")
    results = config.allure_results_dir(run_id)
    if not executable or not results.exists():
        if emit:
            emit(f"allure CLI 未安装，已保留结果目录：{results}")
        return None
    output = config.allure_report_dir(run_id)
    completed = subprocess.run(
        [executable, "generate", str(results), "-o", str(output), "--clean"],
        cwd=config.runtime_root,
        check=False,
    )
    if completed.returncode:
        raise subprocess.CalledProcessError(completed.returncode, completed.args)
    if output.exists():
        record_generated([output], "allure_report", cleanup=False, workspace=config)
        return output
    return None


def _has_openapi_documents(config: WorkspaceConfig) -> bool:
    return any(
        source.is_file() and source.suffix.lower() in {".yaml", ".yml", ".json"}
        or source.is_dir()
        and any(
            item.is_file() and item.suffix.lower() in {".yaml", ".yml", ".json"}
            for item in source.rglob("*")
        )
        for source in config.openapi_inputs()
    )


def _has_design_features(config: WorkspaceConfig) -> bool:
    return any(
        source.is_file() and source.suffix.lower() == ".feature"
        or source.is_dir() and any(source.rglob("*.feature"))
        for source in config.design_feature_inputs()
    )
