"""External workspace configuration and path safety helpers."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
from typing import Any

from jsonschema import Draft202012Validator

from bdd_framework.paths import PROJECT_ROOT
from bdd_framework.yaml_utils import load_yaml


CONFIG_ENV = "AI_BDD_CONFIG"
PROJECT_FIXTURES_ENV = "AI_BDD_PROJECT_FIXTURES"
PROJECT_FIXTURE_CONFIG = PROJECT_ROOT / "tests" / "fixtures" / "external_workspace" / "config" / "ai-bdd.yaml"
CONFIG_SCHEMA = PROJECT_ROOT / "config" / "schema" / "ai-bdd-workspace.schema.json"
_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class WorkspaceConfigError(ValueError):
    """Raised when external workspace configuration is missing or invalid."""


@dataclass(frozen=True)
class WorkspaceConfig:
    """Resolved external workspace contract."""

    config_path: Path
    raw: dict[str, Any]
    input_root: Path
    generated_root: Path
    runtime_root: Path
    report_root: Path

    def input_paths(self, key: str) -> list[Path]:
        values = (self.raw.get("inputs", {}) or {}).get(key, [])
        if isinstance(values, str):
            values = [values]
        return [ensure_within(self._resolve(value, self.input_root), (self.input_root,)) for value in values]

    def generated_path(self, key: str, default: str) -> Path:
        value = (self.raw.get("outputs", {}) or {}).get(key, default)
        return ensure_within(self._resolve(value, self.generated_root), (self.generated_root,))

    def quality_report_dir(self) -> Path:
        value = (self.raw.get("outputs", {}) or {}).get("quality_reports", "quality-coverage")
        return ensure_within(self._resolve(value, self.report_root), (self.report_root,))

    def allure_results_dir(self) -> Path:
        value = (self.raw.get("outputs", {}) or {}).get("allure_results", "allure-results")
        return ensure_within(self._resolve(value, self.runtime_root), (self.runtime_root,))

    def allure_report_dir(self) -> Path:
        value = (self.raw.get("outputs", {}) or {}).get("allure_report", "allure-report")
        return ensure_within(self._resolve(value, self.report_root), (self.report_root,))

    def behavior(self, key: str, default: Any = None) -> Any:
        return (self.raw.get("behavior", {}) or {}).get(key, default)

    def environment(self) -> dict[str, Any]:
        env = dict(self.raw.get("environment", {}) or {})
        env["data_sources"] = self._resolved_data_sources()
        env["dataset_templates"] = self.raw.get("dataset_templates", {}) or {}
        if "headers" not in env:
            env["headers"] = {}
        return env

    def allowed_cleanup_roots(self) -> tuple[Path, Path, Path]:
        return (self.generated_root, self.runtime_root, self.report_root)

    def _resolved_data_sources(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for source in self.raw.get("data_sources", []) or []:
            item = dict(source)
            if item.get("path"):
                item["path"] = str(
                    ensure_within(self._resolve(item["path"], self.input_root), (self.input_root,))
                )
            result.append(item)
        return result

    @staticmethod
    def _resolve(value: str | Path, base: Path) -> Path:
        path = Path(value).expanduser()
        return path.resolve() if path.is_absolute() else (base / path).resolve()


def configure_workspace(config_path: str | Path | None = None, project_fixtures: bool = False) -> Path:
    """Select the explicit external config used by this process and child processes."""
    if config_path and project_fixtures:
        raise WorkspaceConfigError("--config 与 --project-fixtures 不能同时使用")
    if project_fixtures:
        path = PROJECT_FIXTURE_CONFIG
        os.environ[PROJECT_FIXTURES_ENV] = "1"
    elif config_path:
        path = Path(config_path).expanduser()
        os.environ.pop(PROJECT_FIXTURES_ENV, None)
    else:
        configured = os.environ.get(CONFIG_ENV)
        if not configured:
            raise WorkspaceConfigError(
                f"未指定外置配置。请使用 --config /absolute/path/ai-bdd.yaml 或设置 {CONFIG_ENV}"
            )
        path = Path(configured).expanduser()
    resolved = path.resolve()
    inherited_project_fixture = (
        os.environ.get(PROJECT_FIXTURES_ENV) == "1" and resolved == PROJECT_FIXTURE_CONFIG.resolve()
    )
    if not project_fixtures and not inherited_project_fixture and (
        resolved == PROJECT_ROOT or PROJECT_ROOT in resolved.parents
    ):
        raise WorkspaceConfigError(f"正式配置必须位于仓库外；仓库 fixture 仅允许使用 --project-fixtures：{resolved}")
    os.environ[CONFIG_ENV] = str(resolved)
    return resolved


def load_workspace_config(config_path: str | Path | None = None) -> WorkspaceConfig:
    """Load, validate, expand, and resolve the active workspace config."""
    path = Path(config_path).expanduser().resolve() if config_path else _active_config_path()
    if not path.exists():
        raise WorkspaceConfigError(f"外置配置不存在：{path}")
    raw = load_yaml(path)
    if not isinstance(raw, dict):
        raise WorkspaceConfigError(f"外置配置必须是对象：{path}")
    expanded = _expand_env(raw)
    _validate_schema(expanded, path)
    workspace = expanded["workspace"]
    base = path.parent
    config = WorkspaceConfig(
        config_path=path,
        raw=expanded,
        input_root=_resolve_root(workspace["input_root"], base),
        generated_root=_resolve_root(workspace["generated_root"], base),
        runtime_root=_resolve_root(workspace["runtime_root"], base),
        report_root=_resolve_root(workspace["report_root"], base),
    )
    _validate_root_isolation(config)
    _validate_external_roots(config)
    return config


def validate_workspace_inputs(config: WorkspaceConfig) -> list[str]:
    """Return fail-fast preflight errors for required external inputs."""
    errors: list[str] = []
    if not config.input_root.exists():
        errors.append(f"输入根目录不存在：{config.input_root}")
    openapi_paths = config.input_paths("openapi")
    if not openapi_paths:
        errors.append("inputs.openapi 未配置")
    for path in openapi_paths:
        if not path.exists():
            errors.append(f"OpenAPI 输入不存在：{path}")
    for source in config.environment().get("data_sources", []) or []:
        path = source.get("path")
        if path and not Path(path).exists():
            errors.append(f"外部数据源不存在：{path}")
    return errors


def ensure_within(path: Path, roots: tuple[Path, ...] | list[Path]) -> Path:
    """Resolve a path and reject anything outside the declared roots."""
    resolved = path.expanduser().resolve()
    for root in roots:
        root_resolved = root.expanduser().resolve()
        if resolved == root_resolved or root_resolved in resolved.parents:
            return resolved
    allowed = ", ".join(str(item.resolve()) for item in roots)
    raise WorkspaceConfigError(f"路径不在允许范围内：{resolved}；允许根目录：{allowed}")


def _active_config_path() -> Path:
    configured = os.environ.get(CONFIG_ENV)
    if not configured:
        raise WorkspaceConfigError(
            f"未指定外置配置。请使用 --config /absolute/path/ai-bdd.yaml 或设置 {CONFIG_ENV}"
        )
    return Path(configured).expanduser().resolve()


def _resolve_root(value: str, base: Path) -> Path:
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (base / path).resolve()


def _validate_schema(data: dict[str, Any], path: Path) -> None:
    schema = json.loads(CONFIG_SCHEMA.read_text(encoding="utf-8"))
    errors = sorted(Draft202012Validator(schema).iter_errors(data), key=lambda item: list(item.path))
    if not errors:
        return
    details = []
    for error in errors:
        location = ".".join(str(item) for item in error.path) or "<root>"
        details.append(f"{location}: {error.message}")
    raise WorkspaceConfigError(f"外置配置校验失败：{path}\n- " + "\n- ".join(details))


def _validate_root_isolation(config: WorkspaceConfig) -> None:
    roots = {
        "input_root": config.input_root,
        "generated_root": config.generated_root,
        "runtime_root": config.runtime_root,
        "report_root": config.report_root,
    }
    items = list(roots.items())
    conflicts: list[str] = []
    for index, (left_name, left) in enumerate(items):
        for right_name, right in items[index + 1 :]:
            if left == right or left in right.parents or right in left.parents:
                conflicts.append(f"{left_name}={left} 与 {right_name}={right} 不得相同或互相嵌套")
    if conflicts:
        raise WorkspaceConfigError("workspace roots 必须彻底隔离：\n- " + "\n- ".join(conflicts))


def _validate_external_roots(config: WorkspaceConfig) -> None:
    fixture_mode = (
        os.environ.get(PROJECT_FIXTURES_ENV) == "1"
        and config.config_path == PROJECT_FIXTURE_CONFIG.resolve()
    )
    if fixture_mode:
        return
    for name, root in (
        ("input_root", config.input_root),
        ("generated_root", config.generated_root),
        ("runtime_root", config.runtime_root),
        ("report_root", config.report_root),
    ):
        if root == PROJECT_ROOT or PROJECT_ROOT in root.parents:
            raise WorkspaceConfigError(f"正式工作区 {name} 必须位于仓库外：{root}")


def _expand_env(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _expand_env(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_expand_env(item) for item in value]
    if not isinstance(value, str):
        return value

    missing: list[str] = []

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        result = os.environ.get(name)
        if result is None:
            missing.append(name)
            return match.group(0)
        return result

    expanded = _ENV_PATTERN.sub(replace, value)
    if missing:
        raise WorkspaceConfigError(f"配置引用了未设置的环境变量：{', '.join(sorted(set(missing)))}")
    return expanded
