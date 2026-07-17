"""Compile confirmed scenario bindings into executable generic-step Features."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from bdd_framework.bdd.classifier import API_INDIRECT_SCOPE, API_SCOPE, E2E_PENDING_SCOPE
from bdd_framework.runtime.cases import find_case, get_dataset_asset_for_case
from bdd_framework.domain import BindingDocument, BoundOperation, OpenApiOperationIdentity, ScenarioBinding
from bdd_framework.bdd.examples import expand_for_examples, find_placeholders, render_example
from bdd_framework.infrastructure.manifest import record_generated
from bdd_framework.openapi.index import build_operation_index
from bdd_framework.binding.repository import load_binding_documents
from bdd_framework.config.workspace import WorkspaceConfig, ensure_within, load_workspace_config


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
    workspace: WorkspaceConfig | None = None,
) -> CompilationResult:
    """Compile only confirmed API bindings; never translate UI assertions to API assertions."""
    config = workspace or load_workspace_config()
    binding_dir = ensure_within(binding_dir, (config.generated_root,))
    feature_dir = ensure_within(feature_dir, (config.generated_root,))
    documents = load_binding_documents(binding_dir)
    operation_identities = {
        operation.identity.key for operation in build_operation_index(workspace=config)
    }
    blockers: list[str] = []
    skipped: list[str] = []
    compiled_documents: list[tuple[Path, BindingDocument, list[ScenarioBinding]]] = []

    for binding_path, document in documents:
        confirmed: list[ScenarioBinding] = []
        for binding in document.bindings:
            scenario_id = binding.scenario.scenario_id or binding.scenario.name or "<unknown>"
            scope = binding.automation_scope.value
            status = binding.binding_status.value
            if scope == E2E_PENDING_SCOPE or status == "not_applicable":
                skipped.append(f"{scenario_id}: e2e_pending")
                continue
            if scope not in {API_SCOPE, API_INDIRECT_SCOPE}:
                blockers.append(f"{scenario_id}: automation_scope={scope}")
                continue
            if status != "confirmed":
                blockers.append(f"{scenario_id}: binding_status={status}")
                continue
            _validate_confirmed_binding(
                binding.model_dump(mode="python", exclude_none=True),
                binding_path,
                operation_identities,
                config,
            )
            confirmed.append(binding)
        if confirmed:
            compiled_documents.append((binding_path, document, confirmed))

    if blockers and fail_on_unresolved:
        raise BindingCompilationError("存在未解决的 API Binding：\n- " + "\n- ".join(blockers))

    feature_paths: list[Path] = []
    for binding_path, document, bindings in compiled_documents:
        relative = binding_path.relative_to(binding_dir)
        output_path = ensure_within(
            feature_dir / relative.with_name(relative.name.replace(".bindings.yaml", ".feature")),
            (feature_dir,),
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            _compile_document(
                document.model_dump(mode="python", exclude_none=True),
                [item.model_dump(mode="python", exclude_none=True) for item in bindings],
            ),
            encoding="utf-8",
        )
        feature_paths.append(output_path)

    if feature_paths:
        record_generated(feature_paths, "compiled_executable_feature", workspace=config)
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
    placeholders = find_placeholders("\n".join(step_lines))
    if examples and not placeholders:
        raise BindingCompilationError(f"{scenario_id}: examples 未被 case_id/dataset/assertion 占位符引用")
    if placeholders:
        _validate_examples(scenario_id, examples, placeholders)

    if not placeholders:
        return [
            "  " + " ".join(dict.fromkeys(tags)),
            f"  场景: {scenario.get('name', scenario_id)}",
            *[f"    {line}" for line in step_lines],
        ]

    lines: list[str] = []
    for index, row in enumerate(examples, start=1):
        rendered = render_example(binding, row)
        rendered_steps = _compile_operations(rendered.get("operations", []))
        instance_tags = [*tags, f"@ATM-EXAMPLE-{index:03d}"]
        if lines:
            lines.append("")
        lines.extend([
            "  " + " ".join(dict.fromkeys(instance_tags)),
            f"  场景: {scenario.get('name', scenario_id)} [example {index:03d}]",
            *[f"    {line}" for line in rendered_steps],
        ])
    return lines


def _compile_operations(operations: list[dict[str, Any]]) -> list[str]:
    ordered = sorted(enumerate(operations), key=lambda item: (item[1].get("sequence", item[0] + 1), item[0]))
    lines: list[str] = []
    for _, operation in ordered:
        before_mutations = [
            item for item in operation.get("database_mutations", []) or []
            if item.get("phase", "after") == "before"
        ]
        after_mutations = [
            item for item in operation.get("database_mutations", []) or []
            if item.get("phase", "after") == "after"
        ]
        for mutation in before_mutations:
            lines.extend(_compile_database_mutation(mutation))
        case_id = str(operation["case_id"])
        dataset_id = operation.get("dataset_id")
        if dataset_id:
            lines.append(
                f'当 使用数据集 "{_quoted(dataset_id)}"、操作序号 {operation["sequence"]} '
                f'执行接口用例 "{_quoted(case_id)}"'
            )
        else:
            lines.append(f'当 执行接口用例 "{_quoted(case_id)}"，操作序号 {operation["sequence"]}')

        detail_lines = [_compile_assertion(item) for item in operation.get("assertions", []) or []]
        detail_lines.extend(_compile_extract(item) for item in operation.get("extracts", []) or [])
        for database_assertion in operation.get("database_assertions", []) or []:
            detail_lines.extend(_compile_database_assertion(database_assertion))
        for index, detail in enumerate(detail_lines):
            lines.append(("那么 " if index == 0 else "并且 ") + detail)
        for mutation in after_mutations:
            lines.extend(_compile_database_mutation(mutation))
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
        return "响应应符合 OpenAPI operation"
    raise BindingCompilationError(f"不支持的 assertion.type：{assertion_type}")


def _compile_extract(extract: dict[str, Any]) -> str:
    jsonpath = _quoted(extract.get("jsonpath", ""))
    parameter = _quoted(extract.get("parameter", extract.get("param", "")))
    if extract.get("first_non_empty"):
        message = _quoted(extract.get("empty_message", "未提取到非空响应字段"))
        return f'保存首个非空响应字段 "{jsonpath}" 为 "{parameter}"，否则提示 "{message}"'
    return f'保存响应字段 "{jsonpath}" 为 "{parameter}"'


def _compile_database_assertion(spec: dict[str, Any]) -> list[str]:
    query_id = _quoted(spec.get("query_id", ""))
    parameters = _single_quoted_json(spec.get("parameters", {}) or {})
    assertion = spec.get("assertion", {}) or {}
    eventually = spec.get("eventually")
    lines: list[str] = []
    if eventually:
        timeout = _number(eventually.get("timeout_seconds", 60))
        interval = _number(eventually.get("interval_seconds", 2))
        target = _compile_database_assertion_target(assertion)
        lines.append(
            f'在 {timeout} 秒内每 {interval} 秒轮询数据库命名查询 "{query_id}"，'
            f"参数为 '{parameters}'，直到{target}"
        )
    else:
        lines.append(f'执行数据库命名查询 "{query_id}"，参数为 \'{parameters}\'')
        lines.append(_compile_database_assertion_result(assertion))
    for extract in spec.get("extracts", []) or []:
        jsonpath = _quoted(extract.get("jsonpath", ""))
        parameter = _quoted(extract.get("parameter", extract.get("param", "")))
        lines.append(f'保存数据库查询字段 "{jsonpath}" 为 "{parameter}"')
    return lines


def _compile_database_mutation(spec: dict[str, Any]) -> list[str]:
    mutation_id = _quoted(spec.get("mutation_id", ""))
    parameters = _single_quoted_json(spec.get("parameters", {}) or {})
    assertion = spec.get("assertion", {}) or {}
    return [
        f'当 执行数据库命名变更 "{mutation_id}"，参数为 \'{parameters}\'',
        f'那么 数据库变更影响行数应 {assertion.get("operator", "==")} {assertion.get("expected")}',
    ]


def _compile_database_assertion_target(assertion: dict[str, Any]) -> str:
    assertion_type = assertion.get("type")
    if assertion_type == "row_count":
        return f'行数 {assertion.get("operator", "==")} {assertion.get("expected")}'
    if assertion_type == "jsonpath_equals":
        expected = _single_quoted_json(assertion.get("expected"))
        return f'字段 "{_quoted(assertion.get("jsonpath", ""))}" 等于 JSON \'{expected}\''
    raise BindingCompilationError(f"不支持的 database assertion.type：{assertion_type}")


def _compile_database_assertion_result(assertion: dict[str, Any]) -> str:
    assertion_type = assertion.get("type")
    if assertion_type == "row_count":
        return f'数据库查询行数应 {assertion.get("operator", "==")} {assertion.get("expected")}'
    if assertion_type == "jsonpath_equals":
        expected = _single_quoted_json(assertion.get("expected"))
        return (
            f'数据库查询字段 "{_quoted(assertion.get("jsonpath", ""))}" '
            f"应等于 JSON '{expected}'"
        )
    raise BindingCompilationError(f"不支持的 database assertion.type：{assertion_type}")


def _validate_confirmed_binding(
    binding: dict[str, Any],
    path: Path,
    operation_identities: set[str],
    workspace: WorkspaceConfig,
) -> None:
    scenario_id = (binding.get("scenario", {}) or {}).get("scenario_id", "<unknown>")
    review = binding.get("review", {}) or {}
    if not all(str(review.get(key, "")).strip() for key in ("confirmed_by", "confirmed_at", "notes")):
        raise BindingCompilationError(f"{path}: confirmed Binding {scenario_id} 缺少完整人工审核信息")
    operations = binding.get("operations", []) or []
    if not operations:
        raise BindingCompilationError(f"{path}: confirmed Binding {scenario_id} 缺少 operations")
    examples = binding.get("examples", []) or []
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict) or not operation.get("case_id"):
            raise BindingCompilationError(f"{path}: {scenario_id}.operations[{index}] 缺少 case_id")
        operation_placeholders = find_placeholders(operation)
        if operation_placeholders:
            _validate_examples(scenario_id, examples, operation_placeholders)
            resolved_operations = expand_for_examples(operation, examples)
        else:
            resolved_operations = [(operation, None)]
        for resolved_operation, row_index in resolved_operations:
            try:
                _validate_operation_assets(resolved_operation, operation_identities, workspace)
            except Exception as exc:
                row_suffix = f".examples[{row_index}]" if row_index is not None else ""
                raise BindingCompilationError(
                    f"{path}: {scenario_id}.operations[{index}]{row_suffix} 资产校验失败：{exc}"
                ) from exc
        for assertion in operation.get("assertions", []) or []:
            if not isinstance(assertion, dict):
                raise BindingCompilationError(f"{path}: {scenario_id} assertion 必须为对象")
            _compile_assertion(assertion)
        for extract in operation.get("extracts", []) or []:
            if not isinstance(extract, dict) or not extract.get("jsonpath") or not (
                extract.get("parameter") or extract.get("param")
            ):
                raise BindingCompilationError(f"{path}: {scenario_id} extract 缺少 jsonpath/parameter")
        for database_assertion in operation.get("database_assertions", []) or []:
            if not isinstance(database_assertion, dict):
                raise BindingCompilationError(f"{path}: {scenario_id} database_assertion 必须为对象")
            _compile_database_assertion(database_assertion)
        for database_mutation in operation.get("database_mutations", []) or []:
            if not isinstance(database_mutation, dict):
                raise BindingCompilationError(f"{path}: {scenario_id} database_mutation 必须为对象")
            _compile_database_mutation(database_mutation)


def _validate_operation_assets(
    operation: dict[str, Any],
    operation_identities: set[str],
    workspace: WorkspaceConfig,
) -> None:
    bound = BoundOperation.model_validate(operation)
    if bound.identity.key not in operation_identities:
        raise BindingCompilationError(f"不存在 OpenAPI operation：{bound.identity.key}")
    case, _ = find_case(str(operation["case_id"]), workspace)
    case_identity = OpenApiOperationIdentity.model_validate(case.get("openapi", {}))
    if case_identity != bound.identity:
        raise BindingCompilationError(
            f"Binding operation {bound.identity.key} 与 case {bound.case_id} 的 operation 不一致"
        )
    if operation.get("dataset_id"):
        get_dataset_asset_for_case(str(operation["dataset_id"]), case, workspace)


def _validate_examples(scenario_id: str, examples: list[dict[str, Any]], placeholders: set[str]) -> None:
    if not examples:
        raise BindingCompilationError(f"{scenario_id}: 执行步骤包含占位符但 Binding examples 为空")
    for index, row in enumerate(examples):
        if not isinstance(row, dict):
            raise BindingCompilationError(f"{scenario_id}: examples[{index}] 必须为对象")
        missing = placeholders - set(row)
        if missing:
            raise BindingCompilationError(f"{scenario_id}: examples[{index}] 缺少列 {sorted(missing)}")


def _quoted(value: Any) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def _single_quoted_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("'", "\\u0027")


def _number(value: Any) -> str:
    number = float(value)
    return str(int(number)) if number.is_integer() else str(number)


def _table_cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")
