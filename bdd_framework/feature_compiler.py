"""Compile confirmed scenario bindings into executable generic-step Features."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

from bdd_framework.assertion_classifier import API_INDIRECT_SCOPE, API_SCOPE, E2E_PENDING_SCOPE
from bdd_framework.generation_manifest import record_generated
from bdd_framework.scenario_binding import load_binding_documents


class BindingCompilationError(ValueError):
    """Raised when review state or binding content prevents safe compilation."""


@dataclass(frozen=True)
class CompilationResult:
    """Compiler output and intentionally skipped design scenarios."""

    feature_paths: list[Path]
    blockers: list[str]
    skipped: list[str]


def compile_bindings(
    binding_dir: Path,
    feature_dir: Path,
    fail_on_unresolved: bool = True,
) -> CompilationResult:
    """Compile only confirmed API bindings; never translate UI assertions to API assertions."""
    documents = load_binding_documents(binding_dir)
    blockers: list[str] = []
    skipped: list[str] = []
    compiled_documents: list[tuple[Path, dict[str, Any], list[dict[str, Any]]]] = []

    for binding_path, document in documents:
        confirmed: list[dict[str, Any]] = []
        for binding in document.get("bindings", []):
            scenario = binding.get("scenario", {}) or {}
            scenario_id = scenario.get("scenario_id") or scenario.get("name") or "<unknown>"
            scope = binding.get("automation_scope")
            status = binding.get("binding_status")
            if scope == E2E_PENDING_SCOPE or status == "not_applicable":
                skipped.append(f"{scenario_id}: e2e_pending")
                continue
            if scope not in {API_SCOPE, API_INDIRECT_SCOPE}:
                blockers.append(f"{scenario_id}: automation_scope={scope}")
                continue
            if status != "confirmed":
                blockers.append(f"{scenario_id}: binding_status={status}")
                continue
            _validate_confirmed_binding(binding, binding_path)
            confirmed.append(binding)
        if confirmed:
            compiled_documents.append((binding_path, document, confirmed))

    if blockers and fail_on_unresolved:
        raise BindingCompilationError("存在未解决的 API Binding：\n- " + "\n- ".join(blockers))

    feature_paths: list[Path] = []
    for binding_path, document, bindings in compiled_documents:
        relative = binding_path.relative_to(binding_dir)
        output_path = feature_dir / relative.with_name(relative.name.replace(".bindings.yaml", ".feature"))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(_compile_document(document, bindings), encoding="utf-8")
        feature_paths.append(output_path)

    if feature_paths:
        record_generated(feature_paths, "compiled_executable_feature")
    return CompilationResult(feature_paths=feature_paths, blockers=blockers, skipped=skipped)


def _compile_document(document: dict[str, Any], bindings: list[dict[str, Any]]) -> str:
    source = Path(document.get("source_feature", "design.feature")).name
    lines = [
        "# language: zh-CN",
        "@ai-compiled @api @binding-confirmed",
        f"功能: {source} 已确认接口自动化执行",
        "  该文件由设计态 Gherkin 与人工确认 Binding 编译生成，不应手工维护",
    ]
    for binding in bindings:
        lines.extend(["", *_compile_scenario(binding)])
    return "\n".join(lines) + "\n"


def _compile_scenario(binding: dict[str, Any]) -> list[str]:
    scenario = binding.get("scenario", {}) or {}
    scenario_id = str(scenario.get("scenario_id", ""))
    tags = ["@compiled", "@api", f"@{scenario_id}"]
    tags.extend(f"@{item}" for item in (binding.get("requirement", {}) or {}).get("requirement_ids", []))
    examples = binding.get("examples", []) or []
    step_lines = _compile_operations(binding.get("operations", []))
    placeholders = _placeholders("\n".join(step_lines))
    if examples and not placeholders:
        raise BindingCompilationError(f"{scenario_id}: examples 未被 case_id/dataset/assertion 占位符引用")
    if placeholders:
        _validate_examples(scenario_id, examples, placeholders)

    kind = "场景大纲" if placeholders else "场景"
    lines = [
        "  " + " ".join(dict.fromkeys(tags)),
        f"  {kind}: {scenario.get('name', scenario_id)}",
        *[f"    {line}" for line in step_lines],
    ]
    if placeholders:
        headers = list(examples[0].keys())
        lines.extend(["", "    例子:", "      | " + " | ".join(headers) + " |"]) 
        for row in examples:
            lines.append("      | " + " | ".join(_table_cell(row.get(header, "")) for header in headers) + " |")
    return lines


def _compile_operations(operations: list[dict[str, Any]]) -> list[str]:
    ordered = sorted(enumerate(operations), key=lambda item: (item[1].get("sequence", item[0] + 1), item[0]))
    lines: list[str] = []
    for _, operation in ordered:
        case_id = str(operation["case_id"])
        dataset_id = operation.get("dataset_id")
        if dataset_id:
            lines.append(f'当 使用数据集 "{_quoted(dataset_id)}" 执行接口用例 "{_quoted(case_id)}"')
        else:
            lines.append(f'当 执行接口用例 "{_quoted(case_id)}"')

        detail_lines = [_compile_assertion(item) for item in operation.get("assertions", []) or []]
        detail_lines.extend(_compile_extract(item) for item in operation.get("extracts", []) or [])
        for index, detail in enumerate(detail_lines):
            lines.append(("那么 " if index == 0 else "并且 ") + detail)
    return lines


def _compile_assertion(assertion: dict[str, Any]) -> str:
    assertion_type = assertion.get("type")
    if assertion_type == "status_code":
        return f"响应状态码应为 {assertion.get('expected')}"
    if assertion_type == "jsonpath_equals":
        return (
            f'响应字段 "{_quoted(assertion.get("jsonpath", ""))}" '
            f'应等于 "{_quoted(assertion.get("expected", ""))}"'
        )
    if assertion_type == "schema":
        return "响应体应符合 OpenAPI schema"
    raise BindingCompilationError(f"不支持的 assertion.type：{assertion_type}")


def _compile_extract(extract: dict[str, Any]) -> str:
    jsonpath = _quoted(extract.get("jsonpath", ""))
    parameter = _quoted(extract.get("parameter", extract.get("param", "")))
    if extract.get("first_non_empty"):
        message = _quoted(extract.get("empty_message", "未提取到非空响应字段"))
        return f'保存首个非空响应字段 "{jsonpath}" 为 "{parameter}"，否则提示 "{message}"'
    return f'保存响应字段 "{jsonpath}" 为 "{parameter}"'


def _validate_confirmed_binding(binding: dict[str, Any], path: Path) -> None:
    scenario_id = (binding.get("scenario", {}) or {}).get("scenario_id", "<unknown>")
    operations = binding.get("operations", []) or []
    if not operations:
        raise BindingCompilationError(f"{path}: confirmed Binding {scenario_id} 缺少 operations")
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict) or not operation.get("case_id"):
            raise BindingCompilationError(f"{path}: {scenario_id}.operations[{index}] 缺少 case_id")
        for assertion in operation.get("assertions", []) or []:
            if not isinstance(assertion, dict):
                raise BindingCompilationError(f"{path}: {scenario_id} assertion 必须为对象")
            _compile_assertion(assertion)
        for extract in operation.get("extracts", []) or []:
            if not isinstance(extract, dict) or not extract.get("jsonpath") or not (
                extract.get("parameter") or extract.get("param")
            ):
                raise BindingCompilationError(f"{path}: {scenario_id} extract 缺少 jsonpath/parameter")


def _validate_examples(scenario_id: str, examples: list[dict[str, Any]], placeholders: set[str]) -> None:
    if not examples:
        raise BindingCompilationError(f"{scenario_id}: 执行步骤包含占位符但 Binding examples 为空")
    for index, row in enumerate(examples):
        if not isinstance(row, dict):
            raise BindingCompilationError(f"{scenario_id}: examples[{index}] 必须为对象")
        missing = placeholders - set(row)
        if missing:
            raise BindingCompilationError(f"{scenario_id}: examples[{index}] 缺少列 {sorted(missing)}")


def _placeholders(text: str) -> set[str]:
    return set(re.findall(r"<([A-Za-z0-9_\u4e00-\u9fff.-]+)>", text))


def _quoted(value: Any) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def _table_cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")
