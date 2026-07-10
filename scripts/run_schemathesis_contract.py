"""Run Schemathesis 4.x for configured external OpenAPI documents."""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from bdd_framework.artifact_config import openapi_input_paths, output_quality_report_dir
from bdd_framework.env_loader import load_env
from bdd_framework.generation_manifest import record_generated
from bdd_framework.workspace_config import configure_workspace
from bdd_framework.yaml_utils import dump_yaml


def build_command(
    executable: Path,
    openapi: Path,
    base_url: str,
    checks: str,
    ndjson_path: Path,
) -> list[str]:
    """Build the Schemathesis 4.x CLI command."""
    return [
        str(executable),
        "run",
        str(openapi),
        "--url",
        base_url,
        "--checks",
        checks,
        "--report",
        "ndjson",
        "--report-ndjson-path",
        str(ndjson_path),
        "--no-color",
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Schemathesis contract tests.")
    parser.add_argument("openapi", nargs="?", help="Optional configured OpenAPI file override.")
    parser.add_argument("--base-url", help="Override environment.base_url from the external config.")
    parser.add_argument("--checks", default="all", help="Schemathesis checks, default: all")
    parser.add_argument("--config", help="Absolute path to the external workspace config.")
    parser.add_argument("--project-fixtures", action="store_true", help="Use repository fixtures explicitly.")
    args = parser.parse_args()
    configure_workspace(args.config, project_fixtures=args.project_fixtures)

    base_url = args.base_url or str(load_env().get("base_url", ""))
    if not base_url:
        raise ValueError("缺少 Schemathesis base URL：请配置 environment.base_url 或传入 --base-url")
    documents = [Path(args.openapi).expanduser().resolve()] if args.openapi else _configured_documents()
    if not documents:
        raise FileNotFoundError("未发现可执行的 OpenAPI 文档")

    schemathesis = PROJECT_ROOT / "venv" / "bin" / "schemathesis"
    report_dir = output_quality_report_dir() / "schemathesis"
    report_dir.mkdir(parents=True, exist_ok=True)
    results = []
    exit_code = 0
    for index, openapi in enumerate(documents, start=1):
        ndjson_path = report_dir / f"{index:02d}_{openapi.stem}.ndjson"
        command = build_command(schemathesis, openapi, base_url, args.checks, ndjson_path)
        print("$ " + " ".join(command))
        completed = subprocess.run(command, cwd=PROJECT_ROOT, check=False)
        exit_code = max(exit_code, completed.returncode)
        results.append({"openapi": str(openapi), "exit_code": completed.returncode, "report": str(ndjson_path)})
        if ndjson_path.exists():
            record_generated([ndjson_path], "schemathesis_ndjson")

    summary_path = report_dir / "summary.yaml"
    dump_yaml(summary_path, {"version": "1.0", "results": results, "exit_code": exit_code})
    record_generated([summary_path], "schemathesis_summary")
    if exit_code:
        sys.exit(exit_code)


def _configured_documents() -> list[Path]:
    documents: list[Path] = []
    for path in openapi_input_paths():
        if path.is_file():
            documents.append(path)
        elif path.is_dir():
            for pattern in ("*.yaml", "*.yml", "*.json"):
                documents.extend(sorted(path.glob(pattern)))
    return list(dict.fromkeys(documents))


if __name__ == "__main__":
    main()
