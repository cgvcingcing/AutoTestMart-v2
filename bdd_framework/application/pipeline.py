"""Authoritative application orchestration for the complete AI-BDD pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import shutil
import subprocess
from time import perf_counter
from typing import Callable

from bdd_framework import __version__
from bdd_framework.application.cleanup import clean_generated_artifacts
from bdd_framework.application.execution_service import run_behave
from bdd_framework.bdd.compiler import compile_bindings
from bdd_framework.infrastructure.manifest import record_generated
from bdd_framework.infrastructure.yaml import dump_yaml
from bdd_framework.openapi.generator import generate_from_openapi
from bdd_framework.openapi.index import build_operation_index
from bdd_framework.application.report_service import generate_quality_reports
from bdd_framework.binding.generator import generate_bindings
from bdd_framework.config.workspace import (
    WorkspaceConfig,
    WorkspaceConfigError,
    load_workspace_config,
    validate_workspace_inputs,
)
from bdd_framework.domain import ArtifactNames


@dataclass(frozen=True)
class PipelineResult:
    feature_paths: tuple[Path, ...]
    report_paths: tuple[Path, ...]
    behave_exit_code: int
    allure_report: Path | None
    run_id: str = ""
    execution_summary_path: Path | None = None
    performance_summary_path: Path | None = None
    timings_ms: dict[str, float] = field(default_factory=dict)


class PipelineStageError(RuntimeError):
    def __init__(self, stage: str, cause: Exception):
        self.stage = stage
        super().__init__(f"{stage} 失败：{cause}")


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
    pipeline_started = perf_counter()
    timings: dict[str, float] = {}
    config = workspace or load_workspace_config()
    stage_started = perf_counter()
    errors = validate_workspace_inputs(config)
    if errors:
        raise WorkspaceConfigError("外置工作区预检失败：\n- " + "\n- ".join(errors))
    if not _has_openapi_documents(config):
        raise WorkspaceConfigError("未发现 OpenAPI 输入文档，无法建立业务场景 Binding")
    if not _has_design_features(config):
        raise WorkspaceConfigError(
            f"未发现已评审设计态业务 Gherkin：{config.design_feature_inputs()}"
        )
    timings["preflight"] = _elapsed_ms(stage_started)

    should_clean = bool(config.behavior("clean_before_run", True)) if clean is None else clean
    if should_clean:
        stage_started = perf_counter()
        clean_generated_artifacts(emit=emit, workspace=config)
        timings["cleanup"] = _elapsed_ms(stage_started)

    stage_started = perf_counter()
    operations = build_operation_index(workspace=config) if generate_assets else None
    generated = (
        generate_from_openapi(operations=operations, workspace=config)
        if generate_assets
        else []
    )
    bindings = (
        generate_bindings(
            config.design_feature_inputs(),
            config.binding_dir(),
            operations=operations,
            workspace=config,
        )
        if generate_assets
        else []
    )
    timings["asset_generation"] = _elapsed_ms(stage_started)
    if emit:
        action = "generated" if generate_assets else "reused reviewed"
        emit(f"{action} cases/datasets: {len(generated) if generate_assets else 'existing'}")
        emit(
            f"{'generated' if generate_assets else 'reused reviewed'} bindings: "
            f"{len(bindings) if generate_assets else 'existing'}"
        )
    fail_on_unresolved = bool(config.behavior("fail_on_unresolved_binding", True))
    stage_started = perf_counter()
    try:
        compilation = compile_bindings(
            config.binding_dir(),
            config.executable_feature_dir(),
            fail_on_unresolved=fail_on_unresolved,
            workspace=config,
        )
    except Exception as exc:
        raise PipelineStageError("compile", exc) from exc
    timings["compilation"] = _elapsed_ms(stage_started)

    stage_started = perf_counter()
    try:
        dry_run = run_behave(tags=tags, allure=False, dry_run=True, workspace=config)
    except Exception as exc:
        raise PipelineStageError("dry-run", exc) from exc
    timings["dry_run"] = _elapsed_ms(stage_started)
    if dry_run.exit_code:
        timings["total"] = _elapsed_ms(pipeline_started)
        return PipelineResult(
            tuple(compilation.feature_paths),
            (),
            dry_run.exit_code,
            None,
            timings_ms=timings,
        )
    stage_started = perf_counter()
    try:
        execution = run_behave(
            tags=tags,
            allure=allure,
            formatter="pretty",
            workspace=config,
        )
    except Exception as exc:
        raise PipelineStageError("execution", exc) from exc
    timings["execution"] = _elapsed_ms(stage_started)
    run_id = getattr(execution, "run_id", "")
    stage_started = perf_counter()
    try:
        reports = generate_quality_reports(
            config,
            execution_summary_path=getattr(execution, "execution_summary_path", None),
            run_id=run_id or None,
        )
    except Exception as exc:
        raise PipelineStageError("reporting", exc) from exc
    timings["reporting"] = _elapsed_ms(stage_started)
    try:
        stage_started = perf_counter()
        allure_report = _generate_allure_html(config, run_id, emit) if allure else None
        if allure:
            timings["allure"] = _elapsed_ms(stage_started)
        timings["total"] = _elapsed_ms(pipeline_started)
        performance_summary = _write_performance_summary(
            config,
            run_id,
            timings,
            feature_count=len(compilation.feature_paths),
            report_count=len(reports),
        )
    except Exception as exc:
        raise PipelineStageError("reporting", exc) from exc
    return PipelineResult(
        tuple(compilation.feature_paths),
        tuple(reports),
        execution.exit_code,
        allure_report,
        run_id,
        getattr(execution, "execution_summary_path", None),
        performance_summary,
        timings,
    )


def _elapsed_ms(started: float) -> float:
    return round((perf_counter() - started) * 1000, 3)


def _write_performance_summary(
    config: WorkspaceConfig,
    run_id: str,
    timings_ms: dict[str, float],
    *,
    feature_count: int,
    report_count: int,
) -> Path | None:
    if not run_id:
        return None
    path = config.run_evidence_dir(run_id) / ArtifactNames.PERFORMANCE_SUMMARY
    dump_yaml(path, {
        "schema_version": "1.0",
        "framework_version": __version__,
        "run_id": run_id,
        "project_name": config.model.workspace.project_name,
        "requirement_name": config.model.workspace.requirement_name,
        "environment": {
            "name": config.model.environment.name,
            "kind": config.model.environment.kind,
            "base_url": config.model.environment.base_url,
        },
        "timings_ms": timings_ms,
        "counts": {
            "features": feature_count,
            "reports": report_count,
        },
    })
    record_generated([path], "performance_summary", cleanup=False, workspace=config)
    return path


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
