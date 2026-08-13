"""Application-layer preflight: inspect a workspace config without side effects."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bdd_framework.config.workspace import (
    WorkspaceConfig,
    WorkspaceConfigError,
    load_workspace_config,
    validate_workspace_inputs,
    _missing_environment_names,
)
from bdd_framework.infrastructure.yaml import load_yaml


def preflight_workspace_config(config_path: str | Path) -> dict[str, Any]:
    """Inspect one external config without creating workspace directories or exposing secrets."""
    path = Path(config_path).expanduser().resolve()
    errors: list[str] = []
    try:
        raw = load_yaml(path)
    except Exception:
        raw = None
    missing_environment = _missing_environment_names(raw)
    if missing_environment:
        errors.append("配置引用了未设置的环境变量：" + ", ".join(missing_environment))
    try:
        config = load_workspace_config(path, read_only=True)
    except WorkspaceConfigError as exc:
        message = str(exc)
        lines = [line.removeprefix("- ").strip() for line in message.splitlines()[1:] if line.strip()]
        errors.extend(lines or [message])
        return {"valid": False, "config": str(path), "errors": errors}
    except Exception as exc:
        errors.append(f"外置配置无法读取：{path}；{exc}")
        return {"valid": False, "config": str(path), "errors": errors}
    errors.extend(validate_workspace_inputs(config))
    if not any("OpenAPI" in error for error in errors):
        try:
            from bdd_framework.openapi.index import build_operation_index, operations_require_authentication
            operations = build_operation_index(workspace=config)
            if not operations:
                errors.append("OpenAPI 文档没有可执行 operation")
            if operations_require_authentication(operations) and not config.model.environment.headers:
                errors.append("OpenAPI 声明了鉴权，但 environment.headers 未配置鉴权信息")
        except Exception as exc:
            errors.append(f"OpenAPI 校验失败：{exc}")
    return {
        "valid": not errors,
        "config": str(path),
        "workspace": str(config.workspace_root),
        "project_name": config.model.workspace.project_name,
        "requirement_name": config.model.workspace.requirement_name,
        "environment": {
            "name": config.model.environment.name,
            "kind": config.model.environment.kind,
            "base_url": config.model.environment.base_url,
            "authentication": "configured" if config.model.environment.headers else "not_configured",
        },
        "errors": errors,
    }
