"""Run the AI-BDD pipeline locally."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys

PROJECT_ROOT_BOOTSTRAP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT_BOOTSTRAP))

from bdd_framework.artifact_config import (
    clean_before_run,
    openapi_input_paths,
    output_allure_report_dir,
    output_allure_results_dir,
    output_design_feature_dir,
    output_feature_dir,
    output_report_dir,
)
from bdd_framework.paths import PROJECT_ROOT
from bdd_framework.generation_manifest import record_generated
from bdd_framework.workspace_config import (
    WorkspaceConfigError,
    configure_workspace,
    load_workspace_config,
    validate_workspace_inputs,
)


def run(command: list[str]) -> None:
    """Run a command from project root."""
    print("$ " + " ".join(command))
    subprocess.run(command, cwd=PROJECT_ROOT, check=True)


def run_allow_failure(command: list[str]) -> int:
    """Run a command and return its exit code."""
    print("$ " + " ".join(command))
    result = subprocess.run(command, cwd=PROJECT_ROOT, check=False)
    return result.returncode


def main() -> None:
    parser = argparse.ArgumentParser(description="Run full AI-BDD API automation pipeline.")
    parser.add_argument("--config", help="Absolute path to the external workspace config.")
    parser.add_argument("--project-fixtures", action="store_true", help="Use repository fixtures explicitly.")
    parser.add_argument("--no-clean", action="store_true", help="Do not clean manifest-tracked outputs.")
    args = parser.parse_args()

    configure_workspace(args.config, project_fixtures=args.project_fixtures)
    config = load_workspace_config()
    preflight_errors = validate_workspace_inputs(config)
    if preflight_errors:
        raise WorkspaceConfigError("外置工作区预检失败：\n- " + "\n- ".join(preflight_errors))

    python = str(PROJECT_ROOT / "venv" / "bin" / "python")
    behave = str(PROJECT_ROOT / "venv" / "bin" / "behave")
    feature_dir = output_feature_dir()
    allure_results_dir = output_allure_results_dir()
    allure_report_dir = output_allure_report_dir()

    if not args.no_clean and clean_before_run():
        _clean_generated_artifacts()

    if not _has_openapi_documents():
        raise WorkspaceConfigError("未发现 OpenAPI 输入文档，无法建立业务场景 Binding")
    if not _has_design_features():
        raise WorkspaceConfigError(f"未发现设计态业务 Gherkin：{output_design_feature_dir()}")

    run([python, "scripts/generate_openapi_artifacts.py"])
    run([python, "scripts/generate_scenario_bindings.py"])
    run([python, "scripts/compile_scenario_bindings.py"])
    _prepare_external_behave_support(feature_dir)

    feature_targets = _feature_targets(feature_dir)
    if not feature_targets:
        raise WorkspaceConfigError(f"未发现可执行 Feature：{feature_dir}")

    run([behave, *feature_targets, "--dry-run"])

    behave_exit_code = run_allow_failure(
        [
            behave,
            *feature_targets,
            "-f",
            "allure_behave.formatter:AllureFormatter",
            "-o",
            str(allure_results_dir),
            "-f",
            "pretty",
        ]
    )
    if allure_results_dir.exists():
        record_generated([allure_results_dir], "allure_results")
    run([python, "scripts/generate_quality_report.py"])
    run([python, "scripts/generate_unified_quality_report.py"])

    allure = shutil.which("allure")
    if allure:
        run([allure, "generate", str(allure_results_dir), "-o", str(allure_report_dir), "--clean"])
        if allure_report_dir.exists():
            record_generated([allure_report_dir], "allure_report")
    else:
        print(f"allure CLI 未安装，已生成 {allure_results_dir}，可后续安装 CLI 后生成 HTML 报告。")

    if behave_exit_code:
        sys.exit(behave_exit_code)


def _has_openapi_documents() -> bool:
    patterns = ("*.yaml", "*.yml", "*.json")
    for path in openapi_input_paths():
        if path.is_file() and path.name != ".gitkeep":
            return True
        if path.is_dir() and any(item.name != ".gitkeep" for pattern in patterns for item in path.glob(pattern)):
            return True
    return False


def _feature_targets(openapi_feature_dir: Path) -> list[str]:
    if openapi_feature_dir.exists() and any(openapi_feature_dir.glob("*.feature")):
        return [str(openapi_feature_dir)]
    return []


def _has_design_features() -> bool:
    directory = output_design_feature_dir()
    return directory.exists() and any(directory.rglob("*.feature"))


def _clean_generated_artifacts() -> None:
    run([str(PROJECT_ROOT / "venv" / "bin" / "python"), "scripts/clean_ai_bdd_artifacts.py"])
    output_report_dir().mkdir(parents=True, exist_ok=True)


def _prepare_external_behave_support(openapi_feature_dir: Path) -> None:
    openapi_feature_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(PROJECT_ROOT / "features" / "environment.py", openapi_feature_dir / "environment.py")
    shutil.copytree(PROJECT_ROOT / "features" / "steps", openapi_feature_dir / "steps", dirs_exist_ok=True)


if __name__ == "__main__":
    try:
        main()
    except WorkspaceConfigError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
