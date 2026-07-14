"""Application service for executing packaged Behave features."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys

from bdd_framework.behave_support import install_behave_support
from bdd_framework.infrastructure.manifest import record_generated
from bdd_framework.config.workspace import WorkspaceConfig, load_workspace_config


@dataclass(frozen=True)
class BehaveRunResult:
    command: tuple[str, ...]
    exit_code: int
    feature_dir: Path
    allure_results: Path | None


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
        allure_results = config.allure_results_dir()
        allure_results.mkdir(parents=True, exist_ok=True)
        command.extend(["-f", "allure_behave.formatter:AllureFormatter", "-o", str(allure_results)])
    command.extend(["-f", formatter])
    if tags:
        command.extend(["--tags", tags])
    exit_code = subprocess.run(command, cwd=runtime_root, check=False).returncode
    if allure_results and allure_results.exists():
        record_generated([allure_results], "allure_results", workspace=config)
    return BehaveRunResult(tuple(command), exit_code, feature_dir, allure_results)
