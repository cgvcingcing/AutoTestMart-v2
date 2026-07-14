"""Generate versioned API case and dataset scaffolds from OpenAPI operations."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bdd_framework import __version__
from bdd_framework.artifact_config import generation_policy, output_case_dir, output_dataset_dir, output_feature_dir
from bdd_framework.domain import ASSET_SCHEMA_VERSION
from bdd_framework.generation_manifest import record_generated
from bdd_framework.openapi_index import OpenApiOperation, build_operation_index, operations_by_id
from bdd_framework.openapi_naming import build_operation_key_map, field_key, operation_identity
from bdd_framework.yaml_utils import dump_yaml


@dataclass(frozen=True)
class GeneratedArtifacts:
    feature_path: Path | None
    case_path: Path
    dataset_path: Path
    case_id: str
    dataset_ids: list[str]


def generate_from_openapi(
    operation_id: str | None = None,
    source_id: str | None = None,
    feature_dir: Path | None = None,
    case_dir: Path | None = None,
    dataset_dir: Path | None = None,
    include_features: bool = False,
) -> list[GeneratedArtifacts]:
    """Generate execution scaffolds; executable Features still require confirmed Bindings."""
    feature_dir = feature_dir or output_feature_dir()
    case_dir = case_dir or output_case_dir()
    dataset_dir = dataset_dir or output_dataset_dir()
    operations = build_operation_index()
    if operation_id:
        selected = operations_by_id(operations, operation_id, source_id)
        if len(selected) > 1:
            sources = ", ".join(sorted(item.source_id for item in selected))
            raise ValueError(f"operation_id={operation_id} 存在多个来源，请指定 source_id：{sources}")
        operations = selected

    operation_keys = build_operation_key_map(operations)
    return [
        _generate_operation(
            operation,
            operation_keys[operation_identity(operation)],
            feature_dir,
            case_dir,
            dataset_dir,
            include_features,
        )
        for operation in operations
    ]


def _generate_operation(
    operation: OpenApiOperation,
    operation_key: str,
    feature_dir: Path,
    case_dir: Path,
    dataset_dir: Path,
    include_features: bool,
) -> GeneratedArtifacts:
    case_id = f"api.{operation_key}"
    case_path = case_dir / f"api_{operation_key}_cases.yaml"
    dataset_path = dataset_dir / f"api_{operation_key}_datasets.yaml"
    feature_path = feature_dir / f"{operation_key}.feature" if include_features else None

    datasets = _generate_datasets(operation, operation_key, case_id)
    case = _generate_case(operation, operation_key)
    envelope = {"schema_version": ASSET_SCHEMA_VERSION, "framework_version": __version__}
    dump_yaml(case_path, {**envelope, "cases": {case_id: case}})
    dump_yaml(dataset_path, {**envelope, "datasets": datasets})
    generated_paths = [case_path, dataset_path]
    if feature_path is not None:
        feature_path.parent.mkdir(parents=True, exist_ok=True)
        feature_path.write_text(_generate_feature(operation, case_id, operation_key, datasets), encoding="utf-8")
        generated_paths.insert(0, feature_path)
    record_generated(generated_paths, "openapi_execution_artifact")
    return GeneratedArtifacts(feature_path, case_path, dataset_path, case_id, list(datasets))


def _generate_case(operation: OpenApiOperation, operation_key: str) -> dict[str, Any]:
    request: dict[str, Any] = {"method": operation.method, "url": f"{{{{ base_url }}}}{operation.path}"}
    for location, request_key in (("header", "headers"), ("query", "params"), ("path", "path_params")):
        values = _parameter_template(operation, location)
        if values:
            request[request_key] = values

    if operation.request_schema:
        body_template = _schema_template(operation.request_schema)
        media_type = operation.request_media_type.lower()
        if media_type == "application/json" or (media_type.startswith("application/") and media_type.endswith("+json")):
            request["json"] = body_template
        elif media_type == "application/x-www-form-urlencoded":
            request["data"] = body_template
        elif media_type == "multipart/form-data":
            properties = operation.request_schema.get("properties", {}) or {}
            request["files"] = {
                name: body_template[name]
                for name, schema in properties.items()
                if isinstance(schema, dict) and schema.get("format") == "binary"
            }
            request["data"] = {
                name: body_template[name]
                for name, schema in properties.items()
                if not isinstance(schema, dict) or schema.get("format") != "binary"
            }
        else:
            request["data"] = body_template
        if operation.request_media_type:
            request.setdefault("headers", {})["Content-Type"] = operation.request_media_type

    return {
        "schema_version": ASSET_SCHEMA_VERSION,
        "description": operation.summary or operation.operation_id,
        "openapi": operation.identity.model_dump(mode="python"),
        "request": request,
        "unresolved_fields": [],
    }


def _generate_datasets(
    operation: OpenApiOperation,
    operation_key: str,
    case_id: str,
) -> dict[str, dict[str, Any]]:
    policy = generation_policy()
    values, unresolved = _positive_values(operation)
    success_status = _success_status_code(operation.responses, policy.get("positive_status"))
    if success_status is None:
        unresolved.append("expected_status_code")

    datasets: dict[str, dict[str, Any]] = {}
    positive_id = f"api.{operation_key}.positive"
    datasets[positive_id] = _dataset_asset(
        case_id,
        operation,
        title=f"{operation.summary or operation.operation_id} 正向用例",
        purpose="使用 OpenAPI 显式 example/default/const/enum 构造正向数据",
        coverage="positive",
        values=values,
        expected_status_code=success_status,
        unresolved=unresolved,
        method="positive",
    )

    negative_statuses = policy.get("negative_status_by_reason", {}) or {}
    for parameter in operation.parameters:
        name = str(parameter.get("name", ""))
        if not name or parameter.get("in") == "path":
            continue
        empty_values = dict(values)
        empty_values[name] = ""
        empty_status = negative_statuses.get("empty")
        empty_unresolved = [] if empty_status is not None else ["expected_status_code"]
        datasets[f"api.{operation_key}.empty_{field_key(name)}"] = _dataset_asset(
            case_id,
            operation,
            title=f"{name} 为空",
            purpose=f"验证 {name} 为空时接口响应符合显式策略",
            coverage="equivalence_empty",
            values=empty_values,
            expected_status_code=empty_status,
            unresolved=empty_unresolved,
            method="equivalence_empty",
            field=name,
        )
        if parameter.get("required"):
            missing_values = dict(values)
            missing_values.pop(name, None)
            missing_status = negative_statuses.get("missing_required")
            missing_unresolved = [] if missing_status is not None else ["expected_status_code"]
            datasets[f"api.{operation_key}.missing_{field_key(name)}"] = _dataset_asset(
                case_id,
                operation,
                title=f"缺少 {name}",
                purpose=f"验证缺少必填参数 {name} 时接口响应符合显式策略",
                coverage="negative_required",
                values=missing_values,
                expected_status_code=missing_status,
                unresolved=missing_unresolved,
                method="negative_required",
                field=name,
            )
    return datasets


def _dataset_asset(
    case_id: str,
    operation: OpenApiOperation,
    *,
    title: str,
    purpose: str,
    coverage: str,
    values: dict[str, Any],
    expected_status_code: int | None,
    unresolved: list[str],
    method: str,
    field: str | None = None,
) -> dict[str, Any]:
    metadata = {"generation_method": method, "source": "openapi_explicit_values_only"}
    if field:
        metadata["field"] = field
    return {
        "schema_version": ASSET_SCHEMA_VERSION,
        "case_id": case_id,
        "operation": operation.identity.model_dump(mode="python"),
        "title": title,
        "purpose": purpose,
        "coverage": coverage,
        "expected_status_code": expected_status_code,
        "unresolved_fields": sorted(set(unresolved)),
        "values": values,
        "metadata": metadata,
    }


def _positive_values(operation: OpenApiOperation) -> tuple[dict[str, Any], list[str]]:
    values: dict[str, Any] = {}
    unresolved: list[str] = []
    for parameter in operation.parameters:
        name = str(parameter.get("name", ""))
        if not name:
            continue
        resolved, value = _explicit_schema_value(parameter.get("schema", {}) or {}, parameter)
        if resolved:
            values[name] = value
        elif parameter.get("required"):
            unresolved.append(name)
    body_values, body_unresolved = _object_values(operation.request_schema)
    values.update(body_values)
    unresolved.extend(body_unresolved)
    return values, sorted(set(unresolved))


def _object_values(schema: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    if not isinstance(schema, dict):
        return {}, []
    values: dict[str, Any] = {}
    unresolved: list[str] = []
    for name, property_schema in (schema.get("properties", {}) or {}).items():
        resolved, value = _explicit_schema_value(property_schema if isinstance(property_schema, dict) else {})
        if resolved:
            values[name] = value
        else:
            unresolved.append(name)
    return values, unresolved


def _explicit_schema_value(schema: dict[str, Any], container: dict[str, Any] | None = None) -> tuple[bool, Any]:
    container = container or {}
    for source in (container, schema):
        for key in ("example", "default", "const"):
            if key in source:
                return True, source[key]
        enum = source.get("enum")
        if isinstance(enum, list) and enum:
            return True, enum[0]
    schema_type = schema.get("type")
    if schema_type == "object" or "properties" in schema:
        values, unresolved = _object_values(schema)
        return (not unresolved), values
    if schema_type == "array":
        resolved, value = _explicit_schema_value(schema.get("items", {}) or {})
        return (True, [value]) if resolved else (False, None)
    return False, None


def _parameter_template(operation: OpenApiOperation, location: str) -> dict[str, str]:
    return {
        str(parameter["name"]): f"{{{{ {parameter['name']} }}}}"
        for parameter in operation.parameters
        if parameter.get("in") == location and parameter.get("name")
    }


def _schema_template(schema: dict[str, Any]) -> Any:
    if schema.get("type") == "object" or "properties" in schema:
        return {name: f"{{{{ {name} }}}}" for name in (schema.get("properties", {}) or {})}
    return "{{ request_body }}"


def _success_status_code(responses: dict[str, Any], configured: int | None) -> int | None:
    if configured is not None:
        return int(configured)
    codes = sorted(
        int(str(code))
        for code in responses
        if str(code).isdigit() and 200 <= int(str(code)) < 300
    )
    return codes[0] if codes else None


def _generate_feature(
    operation: OpenApiOperation,
    case_id: str,
    operation_key: str,
    datasets: dict[str, dict[str, Any]],
) -> str:
    executable = [
        (dataset_id, dataset)
        for dataset_id, dataset in datasets.items()
        if dataset.get("expected_status_code") is not None and not dataset.get("unresolved_fields")
    ]
    examples = "\n".join(
        "      | {case_id} | {dataset_id} | {status_code} |".format(
            case_id=_table_cell(case_id),
            dataset_id=_table_cell(dataset_id),
            status_code=dataset["expected_status_code"],
        )
        for dataset_id, dataset in executable
    )
    title = operation.summary or operation.operation_id
    return f"""# language: zh-CN
@openapi-scaffold @api @{operation_key}
功能: {title} OpenAPI 执行草稿

  @REQ-OPENAPI-{operation_key.upper()} @api
  场景大纲: {title} 参数化执行
    当 使用数据集 "<dataset_id>" 执行接口用例 "<case_id>"
    那么 响应状态码应为 <status_code>
    并且 响应应符合 OpenAPI operation

    例子:
      | case_id | dataset_id | status_code |
{examples}
"""


def _table_cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")
