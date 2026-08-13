"""Application service for executing packaged Behave features."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import sys

from bdd_framework.behave_support import install_behave_support
from bdd_framework.domain import ArtifactNames, LatestExecutionPointer
from bdd_framework.infrastructure.manifest import record_generated
from bdd_framework.infrastructure.runs import new_run_id
from bdd_framework.config.workspace import WorkspaceConfig, load_workspace_config
from bdd_framework.config.workspace import WorkspaceConfigError
from bdd_framework.infrastructure.yaml import dump_yaml


@dataclass(frozen=True)
class BehaveRunResult:
    command: tuple[str, ...]
    exit_code: int
    feature_dir: Path
    allure_results: Path | None
    run_id: str = ""
    execution_summary_path: Path | None = None


def run_behave(
    *,
    tags: str | None = None,
    allure: bool = False,
    dry_run: bool = False,
    formatter: str = "progress",
    workspace: WorkspaceConfig | None = None,
) -> BehaveRunResult:
    """Run external compiled features with framework-owned hooks and steps."""
    config = workspace or load_workspace_config()
    if not dry_run and config.model.environment.kind == "release":
        raise WorkspaceConfigError("environment.kind=release 为生产环境，当前版本禁止正式执行")
    runtime_root = config.runtime_root
    runtime_root.mkdir(parents=True, exist_ok=True)
    feature_dir = config.executable_feature_dir()
    if not feature_dir.exists() or not any(feature_dir.rglob("*.feature")):
        raise FileNotFoundError(f"未发现可执行 Feature：{feature_dir}")
    support = install_behave_support(feature_dir)
    record_generated(
        [support.environment, support.api_steps, support.database_steps],
        "behave_support",
        workspace=config,
    )
    command = [sys.executable, "-m", "behave", str(feature_dir)]
    run_id = "" if dry_run else new_run_id()
    allure_results: Path | None = None
    if dry_run:
        command.append("--dry-run")
    elif allure:
        try:
            __import__("allure_behave.formatter")
        except ImportError as exc:
            raise RuntimeError(
                "Allure 报告能力未安装；请安装 autotestmart[reporting] 或使用 --no-allure"
            ) from exc
        allure_results = config.allure_results_dir(run_id)
        allure_results.mkdir(parents=True, exist_ok=True)
        command.extend(["-f", "allure_behave.formatter:AllureFormatter", "-o", str(allure_results)])
    command.extend(["-f", formatter])
    if tags:
        command.extend(["--tags", tags])
    environment = os.environ.copy()
    if run_id:
        environment["AUTOTESTMART_RUN_ID"] = run_id
    exit_code = subprocess.run(
        command,
        cwd=runtime_root,
        check=False,
        env=environment,
    ).returncode
    if allure_results and allure_results.exists():
        record_generated(
            [allure_results],
            "allure_results",
            cleanup=False,
            workspace=config,
        )
    summary_path = (
        config.run_evidence_dir(run_id) / ArtifactNames.EXECUTION_SUMMARY
        if run_id
        else None
    )
    if run_id and summary_path is not None and summary_path.is_file():
        pointer = config.latest_execution_manifest_path()
        dump_yaml(
            pointer,
            LatestExecutionPointer(
                run_id=run_id,
                execution_summary=str(summary_path),
            ).model_dump(mode="json"),
        )
        record_generated([pointer], "latest_execution_manifest", workspace=config)
    return BehaveRunResult(
        tuple(command), exit_code, feature_dir, allure_results, run_id, summary_path
    )
