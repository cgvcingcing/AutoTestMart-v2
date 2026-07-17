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
    external_output_root,
    openapi_input_paths,
    output_allure_report_dir,
    output_allure_results_dir,
    output_feature_dir,
    output_report_dir,
)
from bdd_framework.paths import PROJECT_ROOT


GENERATED_DIR = PROJECT_ROOT / "features" / "generated"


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
    parser.add_argument("--no-clean", action="store_true", help="Do not clean configured external output root.")
    args = parser.parse_args()

    python = str(PROJECT_ROOT / "venv" / "bin" / "python")
    behave = str(PROJECT_ROOT / "venv" / "bin" / "behave")
    feature_dir = output_feature_dir()
    allure_results_dir = output_allure_results_dir()
    allure_report_dir = output_allure_report_dir()

    if not args.no_clean and clean_before_run():
        _clean_external_output_root()

    if _has_openapi_documents():
        run([python, "scripts/generate_openapi_datasets.py"])
        run([python, "scripts/generate_openapi_artifacts.py"])
        run([python, "scripts/sync_feature_examples.py", str(feature_dir)])
        _prepare_external_behave_support(feature_dir)
    else:
        print("未发现 OpenAPI 输入文档，跳过 OpenAPI 自动生成。")

    feature_targets = _feature_targets(feature_dir)
    if not feature_targets:
        print("未发现可执行 feature。请先放入真实 OpenAPI，或生成 features/generated/*.feature。")
        return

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
    run([python, "scripts/generate_quality_report.py"])
    run([python, "scripts/generate_unified_quality_report.py"])

    allure = shutil.which("allure")
    if allure:
        run([allure, "generate", str(allure_results_dir), "-o", str(allure_report_dir), "--clean"])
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
    targets = []
    root = external_output_root()
    if root is None and any(GENERATED_DIR.glob("*.feature")):
        targets.append("features/generated")
    if openapi_feature_dir.exists() and any(openapi_feature_dir.glob("*.feature")):
        targets.append(str(openapi_feature_dir.parent if root is not None else openapi_feature_dir))
    return targets


def _clean_external_output_root() -> None:
    root = external_output_root()
    if root is None:
        run([str(PROJECT_ROOT / "venv" / "bin" / "python"), "scripts/clean_ai_bdd_artifacts.py"])
        return
    if root.exists():
        print(f"clean external output: {root}")
        shutil.rmtree(root)
    output_report_dir().mkdir(parents=True, exist_ok=True)


def _prepare_external_behave_support(openapi_feature_dir: Path) -> None:
    if external_output_root() is None:
        return
    feature_root = openapi_feature_dir.parent
    feature_root.mkdir(parents=True, exist_ok=True)
    shutil.copy2(PROJECT_ROOT / "features" / "environment.py", feature_root / "environment.py")
    shutil.copytree(PROJECT_ROOT / "features" / "steps", feature_root / "steps", dirs_exist_ok=True)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
