"""External workspace configuration and path safety helpers."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
from typing import Any

from pydantic import ValidationError

from bdd_framework.config.models import WorkspaceConfigModel
from bdd_framework.infrastructure.paths import PROJECT_ROOT
from bdd_framework.infrastructure.runs import validate_run_id
from bdd_framework.infrastructure.files import atomic_write_text
from bdd_framework.infrastructure.yaml import load_yaml


CONFIG_ENV = "AI_BDD_CONFIG"
_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
SUPPORTED_REQUIREMENT_SUFFIXES = {".md", ".txt", ".pdf", ".docx", ".png", ".jpg", ".jpeg"}
NORMALIZED_REQUIREMENT_PATTERN = re.compile(r"^(?P<date>\d{8})-(?P<sequence>\d{2})\.md$")


class WorkspaceConfigError(ValueError):
    """Raised when external workspace configuration is missing or invalid."""


class WorkspaceConfig:
    """Resolved external workspace contract backed by a strict Pydantic model."""

    def __init__(self, config_path: Path, model: WorkspaceConfigModel):
        self.config_path = config_path
        self.model = model
        base = config_path.parent
        self.workspace_root = _resolve_root(model.workspace.root, base)
        self.input_root = self.workspace_root / "input"
        self.generated_root = self.workspace_root / "generated"
        self.runtime_root = self.workspace_root / "runtime"
        self.report_root = self.workspace_root / "reports"

    def input_paths(self, key: str) -> list[Path]:
        values = getattr(self.model.inputs, key, None)
        if values is None:
            return []
        if isinstance(values, str):
            values = [values]
        return [ensure_within(self._resolve(value, self.input_root), (self.input_root,)) for value in values]

    def generated_path(self, key: str, default: str) -> Path:
        value = getattr(self.model.outputs, key, default)
        return ensure_within(self._resolve(value, self.generated_root), (self.generated_root,))

    def openapi_inputs(self) -> list[Path]:
        return self.input_paths("openapi")

    def raw_requirement_inputs(self) -> list[Path]:
        return self.input_paths("raw_requirements")

    def normalized_prd_inputs(self) -> list[Path]:
        return self.input_paths("normalized_prd")

    def requirement_inputs(self) -> list[Path]:
        return [*self.raw_requirement_inputs(), *self.normalized_prd_inputs()]

    def requirement_scan_paths(self) -> list[Path]:
        """Include generated normalization records beside direct-file raw inputs."""
        paths = self.requirement_inputs()
        for path in self.raw_requirement_inputs():
            root = (path if path.is_dir() else path.parent) / "normalized"
            if root.exists():
                paths.append(root)
        return list(dict.fromkeys(paths))

    def requirement_evidence_files(self) -> list[Path]:
        """Return original materials plus only the current normalized image/document record."""
        originals, normalized = _requirement_files(self.requirement_scan_paths())
        latest = _latest_normalized_requirement(normalized)
        return sorted([*originals, *([latest] if latest else [])])

    def design_feature_inputs(self) -> list[Path]:
        return self.input_paths("bdd_design")

    def clarification_dir(self) -> Path:
        return self.generated_path("clarification", "clarification")

    def normalized_prd_dir(self) -> Path:
        return self.generated_path("normalized_prd", "normalized-prd")

    def design_feature_scaffold_dir(self) -> Path:
        return self.generated_path("bdd_design_scaffold", "bdd-design-scaffold")

    def binding_dir(self) -> Path:
        return self.generated_path("bindings", "bindings")

    def executable_feature_dir(self) -> Path:
        return self.generated_path("executable_features", "executable-features")

    def case_dir(self) -> Path:
        return self.generated_path("cases", "cases")

    def dataset_dir(self) -> Path:
        return self.generated_path("datasets", "datasets")

    def generation_manifest_path(self) -> Path:
        return self.generated_root / "generation-manifest.yaml"

    def quality_report_dir(self) -> Path:
        return ensure_within(
            self._resolve(self.model.outputs.quality_reports, self.report_root),
            (self.report_root,),
        )

    def allure_results_dir(self, run_id: str | None = None) -> Path:
        base = ensure_within(
            self._resolve(self.model.outputs.allure_results, self.runtime_root),
            (self.runtime_root,),
        )
        return ensure_within(base / validate_run_id(run_id), (base,)) if run_id else base

    def allure_report_dir(self, run_id: str | None = None) -> Path:
        base = ensure_within(
            self._resolve(self.model.outputs.allure_report, self.report_root),
            (self.report_root,),
        )
        return ensure_within(base / validate_run_id(run_id), (base,)) if run_id else base

    def run_evidence_dir(self, run_id: str) -> Path:
        return ensure_within(
            self.runtime_root / "runs" / validate_run_id(run_id),
            (self.runtime_root,),
        )

    def run_quality_report_dir(self, run_id: str) -> Path:
        base = self.quality_report_dir()
        return ensure_within(base / "runs" / validate_run_id(run_id), (base,))

    def latest_run_manifest_path(self) -> Path:
        return self.quality_report_dir() / "latest-run.yaml"

    def latest_execution_manifest_path(self) -> Path:
        return self.runtime_root / "latest-execution.yaml"

    def orchestration_dir(self) -> Path:
        return self.generated_path("orchestration", "orchestration")

    def orchestration(self) -> dict[str, Any]:
        return self.model.orchestration.model_dump(mode="python")

    def ensure_managed_roots(self) -> None:
        """Create framework-managed roots without creating or populating business inputs."""
        for root in (self.generated_root, self.runtime_root, self.report_root):
            root.mkdir(parents=True, exist_ok=True)

    def behavior(self, key: str, default: Any = None) -> Any:
        return getattr(self.model.behavior, key, default)

    def environment(self) -> dict[str, Any]:
        env = dict(self.model.environment.variables)
        env["name"] = self.model.environment.name
        env["kind"] = self.model.environment.kind
        env["base_url"] = self.model.environment.base_url
        env["headers"] = dict(self.model.environment.headers)
        env["data_sources"] = self._resolved_data_sources()
        env["dataset_templates"] = self.model.dataset_templates
        return env

    def transport(self) -> dict[str, Any]:
        value = self.model.transport.model_dump(mode="python", exclude_none=True)
        tls = value.get("tls", {})
        for key in ("ca_bundle", "client_cert", "client_key"):
            if tls.get(key):
                tls[key] = str(ensure_within(self._resolve(tls[key], self.input_root), (self.input_root,)))
        return value

    def redaction(self) -> dict[str, Any]:
        return self.model.security.redaction.model_dump(mode="python")

    def openapi_compatibility(self) -> dict[str, Any]:
        return self.model.openapi_compatibility.model_dump(mode="python")

    def matching(self) -> dict[str, Any]:
        return self.model.matching.model_dump(mode="python")

    def classification(self) -> dict[str, Any]:
        return self.model.classification.model_dump(mode="python")

    def ai(self) -> dict[str, Any]:
        return self.model.ai.model_dump(mode="python", exclude_none=True)

    def generation(self) -> dict[str, Any]:
        return self.model.generation.model_dump(mode="python")

    def databases(self) -> dict[str, dict[str, Any]]:
        """Return safe database settings without resolving credential URLs."""
        return {
            name: item.model_dump(mode="python", exclude_none=True)
            for name, item in self.model.databases.items()
        }

    def database_query_paths(self) -> list[Path]:
        return self.input_paths("database_queries")

    def allowed_cleanup_roots(self) -> tuple[Path, Path, Path]:
        return (self.generated_root, self.runtime_root, self.report_root)

    def _resolved_data_sources(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for source in self.model.data_sources:
            item = source.model_dump(mode="python", exclude_none=True)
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


def configure_workspace(config_path: str | Path | None = None) -> Path:
    """Select the explicit external config used by this process and child processes."""
    if config_path:
        path = Path(config_path).expanduser()
    else:
        configured = os.environ.get(CONFIG_ENV)
        if not configured:
            raise WorkspaceConfigError(
                f"未指定外置配置。请使用 --config /absolute/path/ai-bdd.yaml 或设置 {CONFIG_ENV}"
            )
        path = Path(configured).expanduser()
    resolved = path.resolve()
    _validate_external_path(resolved, "外置配置")
    os.environ[CONFIG_ENV] = str(resolved)
    return resolved


def load_workspace_config(
    config_path: str | Path | None = None,
    *,
    read_only: bool = False,
) -> WorkspaceConfig:
    """Load, strictly validate, and resolve the active v2 workspace config."""
    path = Path(config_path).expanduser().resolve() if config_path else _active_config_path()
    _validate_external_path(path, "外置配置")
    if not path.exists():
        raise WorkspaceConfigError(f"外置配置不存在：{path}")
    raw = load_yaml(path)
    if not isinstance(raw, dict):
        raise WorkspaceConfigError(f"外置配置必须是对象：{path}")
    expanded = _expand_env(raw, allow_missing=read_only)
    try:
        model = WorkspaceConfigModel.model_validate(expanded)
    except ValidationError as exc:
        details = []
        for error in exc.errors(include_url=False):
            location = ".".join(str(item) for item in error["loc"]) or "<root>"
            details.append(f"{location}: {error['msg']}")
        raise WorkspaceConfigError(f"外置配置校验失败：{path}\n- " + "\n- ".join(details)) from exc

    config = WorkspaceConfig(path, model)
    _validate_root_isolation(config)
    _validate_external_roots(config)
    if not read_only:
        config.ensure_managed_roots()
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
    requirement_paths = config.requirement_inputs()
    if not requirement_paths:
        errors.append("未配置需求材料；业务需求测试至少需要 inputs.raw_requirements 或 inputs.normalized_prd")
    for path in requirement_paths:
        if not path.exists():
            errors.append(f"需求材料输入不存在：{path}")
    if requirement_paths and all(path.exists() for path in requirement_paths):
        errors.extend(_validate_requirement_materials(config))
    for path in config.database_query_paths():
        if not path.exists():
            errors.append(f"数据库命名查询输入不存在：{path}")
    for source in config.environment().get("data_sources", []) or []:
        path = source.get("path")
        if path and not Path(path).exists():
            errors.append(f"外部数据源不存在：{path}")
    return errors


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
        errors.append(
            "配置引用了未设置的环境变量：" + ", ".join(missing_environment)
        )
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


def ensure_within(path: Path, roots: tuple[Path, ...] | list[Path]) -> Path:
    """Resolve a path and reject anything outside the declared roots."""
    resolved = path.expanduser().resolve()
    for root in roots:
        root_resolved = root.expanduser().resolve()
        if resolved == root_resolved or root_resolved in resolved.parents:
            return resolved
    allowed = ", ".join(str(item.resolve()) for item in roots)
    raise WorkspaceConfigError(f"路径不在允许范围内：{resolved}；允许根目录：{allowed}")


def export_config_schema(path: Path) -> Path:
    """Write the public configuration schema generated from the runtime model."""
    atomic_write_text(
        path,
        json.dumps(WorkspaceConfigModel.model_json_schema(), ensure_ascii=False, indent=2) + "\n",
    )
    return path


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
    for name, root in (
        ("input_root", config.input_root),
        ("generated_root", config.generated_root),
        ("runtime_root", config.runtime_root),
        ("report_root", config.report_root),
    ):
        _validate_external_path(root, f"正式工作区 {name} ")


def _validate_external_path(path: Path, label: str) -> None:
    if path == PROJECT_ROOT or PROJECT_ROOT in path.parents:
        raise WorkspaceConfigError(f"{label}必须位于仓库外：{path}")


def _expand_env(value: Any, *, allow_missing: bool = False) -> Any:
    if isinstance(value, dict):
        return {key: _expand_env(item, allow_missing=allow_missing) for key, item in value.items()}
    if isinstance(value, list):
        return [_expand_env(item, allow_missing=allow_missing) for item in value]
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
    if missing and not allow_missing:
        raise WorkspaceConfigError(f"配置引用了未设置的环境变量：{', '.join(sorted(set(missing)))}")
    return expanded


def _requirement_files(paths: list[Path]) -> tuple[list[Path], list[Path]]:
    originals: list[Path] = []
    normalized: list[Path] = []
    for path in paths:
        candidates = [path] if path.is_file() else list(path.rglob("*")) if path.is_dir() else []
        for candidate in candidates:
            if not candidate.is_file() or candidate.name.startswith("."):
                continue
            relative_parts = candidate.relative_to(path if path.is_dir() else path.parent).parts[:-1]
            if candidate.parent.name == "normalized" or "normalized" in relative_parts:
                normalized.append(candidate)
            else:
                originals.append(candidate)
    return sorted(set(originals)), sorted(set(normalized))


def _latest_normalized_requirement(paths: list[Path]) -> Path | None:
    matched = [path for path in paths if NORMALIZED_REQUIREMENT_PATTERN.fullmatch(path.name)]
    return max(matched, key=lambda path: path.name) if matched else None


def _validate_requirement_materials(config: WorkspaceConfig) -> list[str]:
    errors: list[str] = []
    originals, normalized = _requirement_files(config.requirement_scan_paths())
    unsupported = [path for path in originals if path.suffix.lower() not in SUPPORTED_REQUIREMENT_SUFFIXES]
    errors.extend(f"不支持的需求材料格式：{path}" for path in unsupported)
    empty = [path for path in originals if path.suffix.lower() in SUPPORTED_REQUIREMENT_SUFFIXES and path.stat().st_size == 0]
    errors.extend(f"需求材料为空：{path}" for path in empty)
    if not originals:
        errors.append("需求材料路径下没有可读取的原型、截图、PRD、需求文档或验收说明")
        return errors
    invalid_normalized = [path for path in normalized if not NORMALIZED_REQUIREMENT_PATTERN.fullmatch(path.name)]
    errors.extend(
        f"规范化需求文件名无效，应为 YYYYMMDD-NN.md：{path}" for path in invalid_normalized
    )
    requires_normalization = any(path.suffix.lower() not in {".md", ".txt"} for path in originals)
    latest = _latest_normalized_requirement(normalized)
    if requires_normalization and latest is None:
        errors.append("PDF、Word、原型图或截图尚未生成 normalized/YYYYMMDD-NN.md")
    elif latest is not None:
        errors.extend(_validate_normalized_requirement(latest, originals))
    return errors


def _validate_normalized_requirement(path: Path, originals: list[Path]) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return [f"规范化需求无法读取：{path}；{exc}"]
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        return [f"规范化需求缺少 YAML 元数据：{path}"]
    _, metadata_text, _ = text.split("---\n", 2)
    try:
        metadata = load_yaml_text(metadata_text)
    except Exception as exc:
        return [f"规范化需求元数据无法读取：{path}；{exc}"]
    sources = metadata.get("sources") if isinstance(metadata, dict) else None
    if not isinstance(sources, list):
        return [f"规范化需求 metadata.sources 必须是数组：{path}"]
    recorded = {
        str(Path(item.get("path", "")).expanduser().resolve()): item.get("sha256")
        for item in sources
        if isinstance(item, dict)
    }
    errors: list[str] = []
    current_paths = {str(source.resolve()) for source in originals}
    removed_paths = sorted(set(recorded) - current_paths)
    errors.extend(f"规范化需求记录了已移除的材料：{source}" for source in removed_paths)
    for source in originals:
        expected = sha256_file(source)
        actual = recorded.get(str(source.resolve()))
        if actual != expected:
            errors.append(f"规范化需求已过期或未覆盖材料：{source}")
    return errors


def load_yaml_text(value: str) -> Any:
    import yaml

    return yaml.safe_load(value)


def sha256_file(path: Path) -> str:
    from hashlib import sha256

    digest = sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _missing_environment_names(value: Any) -> list[str]:
    names: set[str] = set()
    if isinstance(value, dict):
        for item in value.values():
            names.update(_missing_environment_names(item))
    elif isinstance(value, list):
        for item in value:
            names.update(_missing_environment_names(item))
    elif isinstance(value, str):
        names.update(
            match.group(1)
            for match in _ENV_PATTERN.finditer(value)
            if os.environ.get(match.group(1)) is None
        )
    return sorted(names)
