"""Application service for executing packaged Behave features."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys

from bdd_framework.artifact_config import output_allure_results_dir, output_feature_dir
from bdd_framework.behave_support import install_behave_support
from bdd_framework.generation_manifest import record_generated
from bdd_framework.workspace_config import load_workspace_config


@dataclass(frozen=True)
class BehaveRunResult:
    command: tuple[str, ...]
    exit_code: int
    feature_dir: Path
    allure_results: Path | None


def run_behave(
    *,
    tags: str | None = None,
    allure: bool = True,
    dry_run: bool = False,
    formatter: str = "progress",
) -> BehaveRunResult:
    """Run external compiled features with framework-owned hooks and steps."""
    config = load_workspace_config()
    runtime_root = config.runtime_root
    runtime_root.mkdir(parents=True, exist_ok=True)
    feature_dir = output_feature_dir()
    if not feature_dir.exists() or not any(feature_dir.glob("*.feature")):
        raise FileNotFoundError(f"未发现可执行 Feature：{feature_dir}")
    install_behave_support(feature_dir)
    command = [sys.executable, "-m", "behave", str(feature_dir)]
    allure_results: Path | None = None
    if dry_run:
        command.append("--dry-run")
    elif allure:
        allure_results = output_allure_results_dir()
        allure_results.mkdir(parents=True, exist_ok=True)
        command.extend(["-f", "allure_behave.formatter:AllureFormatter", "-o", str(allure_results)])
    command.extend(["-f", formatter])
    if tags:
        command.extend(["--tags", tags])
    exit_code = subprocess.run(command, cwd=runtime_root, check=False).returncode
    if allure_results and allure_results.exists():
        record_generated([allure_results], "allure_results")
    return BehaveRunResult(tuple(command), exit_code, feature_dir, allure_results)
