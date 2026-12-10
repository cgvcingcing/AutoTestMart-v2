"""External Channel-1 executor registry, manifest discovery, and safe invocation."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from bdd_framework.config.redaction import (
    contains_unredacted_sensitive_data,
    redact_data,
)
from bdd_framework.qa.config import QAError, require_external
from bdd_framework.qa.contracts import (
    ErrorDetail,
    ExecutionResult,
    ExecutorManifest,
    PlanEntry,
    ResultItem,
    ResultSummary,
)
from bdd_framework.qa.models import now

DEFAULT_EXECUTORS_PATH = Path.home() / ".config" / "autotestmart" / "executors.yaml"


class ExecutorEntryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command: list[str] = Field(min_length=1)
    cwd: Path | None = None
    timeout_seconds: float = Field(default=180.0, gt=0, le=3600.0)


class ExecutorsRegistryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    executors: dict[str, ExecutorEntryConfig] = Field(default_factory=dict)


@dataclass(frozen=True)
class RegisteredExecutor:
    alias: str
    command: tuple[str, ...]
    cwd: Path | None
    timeout_seconds: float
    source_path: Path


def resolve_registry_path(explicit: Path | None = None, config_executors: Path | None = None) -> Path:
    """Resolve the external executor registry path (explicit > project config > user default)."""
    chosen = explicit or config_executors or DEFAULT_EXECUTORS_PATH
    resolved = chosen.expanduser().resolve()
    require_external(resolved)
    return resolved


def load_executors_registry(
    explicit: Path | None = None,
    *,
    config_executors: Path | None = None,
    allow_missing: bool = False,
) -> dict[str, RegisteredExecutor]:
    """Load external executor definitions without reading any credentials or secrets."""
    path = resolve_registry_path(explicit, config_executors)
    if not path.is_file():
        if allow_missing:
            return {}
        raise QAError(
            f"未找到外部执行器注册表：{path}。请参考 config/templates/executors.example.yaml 在仓库外创建。"
        )
    try:
        if path.stat().st_size > 200_000:
            raise QAError("执行器注册表文件过大，请只填写执行器启动命令和工作目录。")
        raw = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        model = ExecutorsRegistryConfig.model_validate({} if raw is None else raw)
    except (OSError, UnicodeError, yaml.YAMLError):
        raise QAError(f"无法读取执行器注册表：{path}，请检查路径、UTF-8 编码和 YAML 格式。") from None
    except ValidationError as error:
        fields = ", ".join(".".join(str(part) for part in issue["loc"]) for issue in error.errors())
        raise QAError(f"执行器注册表格式不符合要求，请检查字段：{fields}。") from None

    registry: dict[str, RegisteredExecutor] = {}
    for alias, entry in model.executors.items():
        cwd = None
        if entry.cwd is not None:
            expanded = entry.cwd.expanduser()
            cwd = (expanded if expanded.is_absolute() else path.parent / expanded).resolve()
            require_external(cwd)
            if not cwd.is_dir():
                raise QAError(f"执行器 {alias} 的工作目录不存在：{cwd}")
        registry[alias] = RegisteredExecutor(
            alias=alias,
            command=tuple(entry.command),
            cwd=cwd,
            timeout_seconds=entry.timeout_seconds,
            source_path=path,
        )
    return registry


def discover_executor(executor: RegisteredExecutor) -> ExecutorManifest:
    """Invoke `<command> manifest --json` and strictly validate `atm.executor.manifest.v1`."""
    argv = [*executor.command, "manifest", "--json"]
    try:
        completed = subprocess.run(
            argv,
            cwd=str(executor.cwd) if executor.cwd else None,
            capture_output=True,
            text=True,
            timeout=min(30.0, executor.timeout_seconds),
            check=False,
        )
    except FileNotFoundError as exc:
        raise QAError(f"无法启动执行器 {executor.alias}：找不到可执行文件 {executor.command[0]}。") from exc
    except subprocess.TimeoutExpired as exc:
        raise QAError(f"发现执行器 {executor.alias} 能力清单超时。") from exc
    except OSError as exc:
        raise QAError(f"启动执行器 {executor.alias} 失败：{exc}") from exc

    if completed.returncode != 0:
        detail = str(redact_data((completed.stderr or completed.stdout).strip()[:400]))
        raise QAError(f"执行器 {executor.alias} manifest 返回退出码 {completed.returncode}：{detail or '无错误输出'}")
    try:
        raw = json.loads(completed.stdout)
        return ExecutorManifest.model_validate(raw)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise QAError(f"执行器 {executor.alias} 返回的 manifest 不符合 atm.executor.manifest.v1 协议：{exc}") from exc


def _build_invocation_args(entry: PlanEntry, output_file: Path | None) -> list[str]:
    argv = [*entry.command, *entry.args]
    if entry.dry_run and entry.dry_run_flag and entry.dry_run_flag not in argv:
        argv.append(entry.dry_run_flag)
    if entry.supports_scenario_id and entry.scenario_id and "--scenario-id" not in argv:
        argv.extend(["--scenario-id", entry.scenario_id])
    if entry.supports_output_file and output_file is not None and "--output" not in argv:
        argv.extend(["--output", str(output_file)])
    if entry.result_flag:
        if len(entry.result_flag) == 1:
            if entry.result_flag[0] not in argv:
                argv.append(entry.result_flag[0])
        else:
            flag_key = entry.result_flag[0]
            if flag_key not in argv:
                argv.extend(entry.result_flag)
    return argv


def _sanitize_result_payload(raw_data: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Run secondary redaction check; redact in place and flag if unredacted secrets slipped through."""
    if not contains_unredacted_sensitive_data(raw_data):
        return raw_data, False
    cleaned = redact_data(raw_data)
    if isinstance(cleaned, dict):
        meta = dict(cleaned.get("meta") or {}) if isinstance(cleaned.get("meta"), dict) else {}
        meta["redaction_warning"] = "控制面二次脱敏检测到潜在敏感值，已自动遮盖。"
        cleaned["meta"] = meta
        return cleaned, True
    return raw_data, True


def _apply_scenario_mapping(result: ExecutionResult, entry: PlanEntry) -> ExecutionResult:
    if not entry.scenario_map and not entry.scenario_id:
        return result
    updated_items: list[ResultItem] = []
    for item in result.items:
        mapped = entry.scenario_map.get(item.item_id) or item.scenario_id
        if mapped is None and len(result.items) == 1 and entry.scenario_id:
            mapped = entry.scenario_id
        updated_items.append(item.model_copy(update={"scenario_id": mapped}))
    return result.model_copy(
        update={
            "scenario_id": result.scenario_id or entry.scenario_id,
            "items": updated_items,
        }
    )


def _fallback_error_result(
    entry: PlanEntry,
    *,
    code: str,
    message: str,
    started_at: str,
    duration_ms: float,
    retryable: bool = False,
) -> ExecutionResult:
    safe_msg = str(redact_data(message))[:1000]
    err = ErrorDetail(code=code, step=entry.capability, message=safe_msg, retryable=retryable)
    item = ResultItem(
        item_id=entry.entry_id,
        scenario_id=entry.scenario_id,
        title=entry.title or f"{entry.executor_id}:{entry.capability}",
        category=entry.executor_id,
        status="error",
        channel="executor",
        duration_ms=duration_ms,
        note=safe_msg,
    )
    return ExecutionResult(
        executor_id=entry.executor_id,
        capability=entry.capability,
        scenario_id=entry.scenario_id,
        status="error",
        mode=entry.effective_mode,
        dry_run=entry.dry_run,
        started_at=started_at,
        finished_at=now(),
        duration_ms=duration_ms,
        summary=ResultSummary(total=1, error=1, headline=safe_msg),
        items=[item],
        error=err,
    )


def run_plan_entry(
    executor: RegisteredExecutor,
    entry: PlanEntry,
) -> ExecutionResult:
    """Execute one approved or read-only PlanEntry and return a redacted `atm.result.v1` envelope."""
    started_at = now()
    started = perf_counter()
    with TemporaryDirectory(prefix="qa-agent-exec-") as scratch:
        output_file = Path(scratch) / "result.json" if entry.supports_output_file else None
        argv = [*executor.command, *_build_invocation_args(entry, output_file)]
        try:
            completed = subprocess.run(
                argv,
                cwd=str(executor.cwd) if executor.cwd else None,
                capture_output=True,
                text=True,
                timeout=executor.timeout_seconds,
                check=False,
            )
        except FileNotFoundError:
            return _fallback_error_result(
                entry,
                code="EXECUTOR_NOT_FOUND",
                message=f"找不到执行器命令：{executor.command[0]}",
                started_at=started_at,
                duration_ms=round((perf_counter() - started) * 1000, 3),
            )
        except subprocess.TimeoutExpired:
            return _fallback_error_result(
                entry,
                code="EXECUTOR_TIMEOUT",
                message=f"执行器 {executor.alias}:{entry.capability} 超时（>{executor.timeout_seconds:g}s）。",
                started_at=started_at,
                duration_ms=round((perf_counter() - started) * 1000, 3),
                retryable=True,
            )
        except OSError as exc:
            return _fallback_error_result(
                entry,
                code="EXECUTOR_OS_ERROR",
                message=f"执行器启动失败：{exc}",
                started_at=started_at,
                duration_ms=round((perf_counter() - started) * 1000, 3),
            )

        elapsed_ms = round((perf_counter() - started) * 1000, 3)
        raw_text = ""
        if output_file is not None and output_file.is_file():
            try:
                raw_text = output_file.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                raw_text = ""
        if not raw_text.strip():
            raw_text = completed.stdout or ""

        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            stderr_preview = (completed.stderr or completed.stdout or "").strip()[:500]
            return _fallback_error_result(
                entry,
                code="INVALID_EXECUTOR_JSON",
                message=(
                    f"执行器 {executor.alias}:{entry.capability} 返回退出码 {completed.returncode}，"
                    f"但未输出合法 JSON：{stderr_preview or 'stdout 为空'}"
                ),
                started_at=started_at,
                duration_ms=elapsed_ms,
            )

        if not isinstance(parsed, dict):
            return _fallback_error_result(
                entry,
                code="INVALID_EXECUTOR_SCHEMA",
                message=f"执行器 {executor.alias}:{entry.capability} 输出的 JSON 顶层必须是对象。",
                started_at=started_at,
                duration_ms=elapsed_ms,
            )

        sanitized, _ = _sanitize_result_payload(parsed)
        try:
            result = ExecutionResult.model_validate(sanitized)
        except ValidationError as exc:
            fields = ", ".join(".".join(str(part) for part in issue["loc"]) for issue in exc.errors()[:6])
            return _fallback_error_result(
                entry,
                code="INVALID_EXECUTOR_SCHEMA",
                message=f"执行器输出不符合 atm.result.v1 协议（字段：{fields}）。",
                started_at=started_at,
                duration_ms=elapsed_ms,
            )

        result = _apply_scenario_mapping(result, entry)
        if completed.returncode == 1 and result.status in {"passed", "dry_run"}:
            result = result.model_copy(update={"status": "failed"})
        elif completed.returncode not in {0, 1} and result.status != "error":
            result = result.model_copy(
                update={
                    "status": "error",
                    "error": result.error
                    or ErrorDetail(
                        code="NONZERO_EXIT",
                        step=entry.capability,
                        message=f"执行器返回非零退出码 {completed.returncode}。",
                    ),
                }
            )
        return result


def load_result_file(path: Path) -> ExecutionResult:
    """Read and validate an existing external `atm.result.v1` JSON file with secondary redaction."""
    resolved = path.expanduser().resolve()
    require_external(resolved)
    try:
        if resolved.stat().st_size > 20_000_000:
            raise QAError(f"结果文件过大：{resolved.name}")
        raw = json.loads(resolved.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise QAError(f"无法读取结果 JSON 文件：{resolved}") from None
    if not isinstance(raw, dict):
        raise QAError(f"结果 JSON 顶层应为对象：{resolved.name}")
    sanitized, _ = _sanitize_result_payload(raw)
    try:
        return ExecutionResult.model_validate(sanitized)
    except ValidationError as exc:
        fields = ", ".join(".".join(str(part) for part in issue["loc"]) for issue in exc.errors()[:8])
        raise QAError(f"结果文件 {resolved.name} 不符合 atm.result.v1 协议（字段：{fields}）。") from None
