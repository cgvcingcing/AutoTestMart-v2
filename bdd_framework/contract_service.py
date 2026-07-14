"""Application service for configured Schemathesis contract checks."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
from typing import Callable

from bdd_framework.artifact_config import openapi_input_paths, output_quality_report_dir
from bdd_framework.contract_runner import build_command, find_schemathesis_executable, printable_command
from bdd_framework.domain import ArtifactNames
from bdd_framework.env_loader import load_env
from bdd_framework.generation_manifest import record_generated
from bdd_framework.workspace_config import ensure_within, load_workspace_config
from bdd_framework.yaml_utils import dump_yaml


@dataclass(frozen=True)
class ContractRunResult:
    summary_path: Path
    document_count: int
    exit_code: int


def run_contract_checks(
    *,
    openapi: Path | None = None,
    base_url: str | None = None,
    checks: str = "all",
    emit: Callable[[str], None] | None = None,
) -> ContractRunResult:
    """Run contract checks and always write a machine-readable aggregate summary."""
    config = load_workspace_config()
    environment = load_env()
    resolved_base_url = base_url or str(environment.get("base_url", ""))
    if not resolved_base_url:
        raise ValueError("缺少 Schemathesis base URL：请配置 environment.base_url 或传入 --base-url")
    documents = (
        [ensure_within(openapi.expanduser().resolve(), (config.input_root,))]
        if openapi
        else _configured_documents()
    )
    if not documents:
        raise FileNotFoundError("未发现可执行的 OpenAPI 文档")
    executable = find_schemathesis_executable()
    if not executable:
        raise FileNotFoundError("当前 Python 环境未安装 Schemathesis；请安装项目依赖")

    report_dir = output_quality_report_dir() / "schemathesis"
    report_dir.mkdir(parents=True, exist_ok=True)
    config.runtime_root.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, object]] = []
    exit_code = 0
    generated: list[Path] = []
    for index, document in enumerate(documents, start=1):
        report = report_dir / f"{index:02d}_{document.stem}_{ArtifactNames.CONTRACT_NDJSON}"
        command = build_command(
            executable,
            document,
            resolved_base_url,
            checks,
            report,
            headers=environment.get("headers", {}),
        )
        if emit:
            emit(printable_command(command))
        completed = subprocess.run(command, cwd=config.runtime_root, check=False)
        exit_code = max(exit_code, completed.returncode)
        results.append(
            {"openapi": str(document), "exit_code": completed.returncode, "report": str(report)}
        )
        if report.exists():
            generated.append(report)

    summary_path = report_dir / ArtifactNames.CONTRACT_SUMMARY.replace(".md", ".yaml")
    dump_yaml(summary_path, {"version": "1.0", "results": results, "exit_code": exit_code})
    record_generated([*generated, summary_path], "schemathesis_contract")
    return ContractRunResult(summary_path, len(documents), exit_code)


def _configured_documents() -> list[Path]:
    documents: list[Path] = []
    for source in openapi_input_paths():
        if source.is_file() and source.suffix.lower() in {".yaml", ".yml", ".json"}:
            documents.append(source)
        elif source.is_dir():
            documents.extend(
                path
                for path in source.rglob("*")
                if path.is_file() and path.suffix.lower() in {".yaml", ".yml", ".json"}
            )
    return sorted(dict.fromkeys(documents))
