"""Application service for configured Schemathesis contract checks."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
from typing import Callable

from bdd_framework.application.contract_runner import build_command, find_schemathesis_executable, printable_command
from bdd_framework.config.models import EnvironmentConfig
from bdd_framework.domain import ArtifactNames
from bdd_framework.infrastructure.manifest import record_generated
from bdd_framework.config.workspace import WorkspaceConfig, ensure_within, load_workspace_config
from bdd_framework.infrastructure.yaml import dump_yaml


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
    workspace: WorkspaceConfig | None = None,
) -> ContractRunResult:
    """Run contract checks and always write a machine-readable aggregate summary."""
    config = workspace or load_workspace_config()
    environment = config.environment()
    resolved_base_url = _validated_base_url(base_url or str(environment.get("base_url", "")))
    documents = (
        [ensure_within(openapi.expanduser().resolve(), (config.input_root,))]
        if openapi
        else _configured_documents(config)
    )
    if not documents:
        raise FileNotFoundError("未发现可执行的 OpenAPI 文档")
    executable = find_schemathesis_executable()
    if not executable:
        raise FileNotFoundError(
            "当前 Python 环境未安装 Schemathesis；请安装 autotestmart[contract]"
        )

    report_dir = config.quality_report_dir() / "schemathesis"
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
            emit(printable_command(command, workspace=config))
        completed = subprocess.run(command, cwd=config.runtime_root, check=False)
        exit_code = max(exit_code, completed.returncode)
        results.append(
            {"openapi": str(document), "exit_code": completed.returncode, "report": str(report)}
        )
        if report.exists():
            generated.append(report)

    summary_path = report_dir / ArtifactNames.CONTRACT_SUMMARY.replace(".md", ".yaml")
    dump_yaml(summary_path, {"version": "2.0", "results": results, "exit_code": exit_code})
    record_generated([*generated, summary_path], "schemathesis_contract", workspace=config)
    return ContractRunResult(summary_path, len(documents), exit_code)


def _validated_base_url(value: str) -> str:
    if not value:
        raise ValueError("缺少 Schemathesis base URL：请配置 environment.base_url 或传入 --base-url")
    try:
        return EnvironmentConfig(base_url=value).base_url
    except ValueError:
        raise ValueError(
            "Schemathesis base URL 必须是无 userinfo、query 和 fragment 的 http/https 基础地址"
        ) from None


def _configured_documents(config: WorkspaceConfig) -> list[Path]:
    documents: list[Path] = []
    for source in config.openapi_inputs():
        if source.is_file() and source.suffix.lower() in {".yaml", ".yml", ".json"}:
            documents.append(source)
        elif source.is_dir():
            documents.extend(
                path
                for path in source.rglob("*")
                if path.is_file() and path.suffix.lower() in {".yaml", ".yml", ".json"}
            )
    return sorted(dict.fromkeys(documents))
