"""Generate versioned API case and dataset scaffolds from OpenAPI operations."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bdd_framework import __version__
from bdd_framework.config.workspace import WorkspaceConfig, ensure_within, load_workspace_config
from bdd_framework.domain import ASSET_SCHEMA_VERSION
from bdd_framework.infrastructure.manifest import record_generated
from bdd_framework.openapi.index import OpenApiOperation, build_operation_index, operations_by_id
from bdd_framework.openapi.naming import build_operation_key_map, field_key, operation_identity
from bdd_framework.infrastructure.yaml import dump_yaml


@dataclass(frozen=True)
class GeneratedArtifacts:
    case_path: Path
    dataset_path: Path
    case_id: str
    dataset_ids: list[str]


def generate_from_openapi(
    operation_id: str | None = None,
    source_id: str | None = None,
    case_dir: Path | None = None,
    dataset_dir: Path | None = None,
    workspace: WorkspaceConfig | None = None,
    operations: list[OpenApiOperation] | None = None,
) -> list[GeneratedArtifacts]:
    """Generate Case and Dataset scaffolds from OpenAPI operations."""
    config = workspace or load_workspace_config()
    case_dir = case_dir or config.case_dir()
    dataset_dir = dataset_dir or config.dataset_dir()
    case_dir = ensure_within(case_dir, (config.generated_root,))
    dataset_dir = ensure_within(dataset_dir, (config.generated_root,))
    operations = build_operation_index(workspace=config) if operations is None else operations
    policy = config.generation()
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
            case_dir,
            dataset_dir,
            policy,
            config,
        )
        for operation in operations
    ]


def _generate_operation(
    operation: OpenApiOperation,
    operation_key: str,
    case_dir: Path,
    dataset_dir: Path,
    policy: dict[str, Any],
    workspace: WorkspaceConfig,
) -> GeneratedArtifacts:
    case_id = f"api.{operation_key}"
    case_path = ensure_within(case_dir / f"api_{operation_key}_cases.yaml", (case_dir,))
    dataset_path = ensure_within(dataset_dir / f"api_{operation_key}_datasets.yaml", (dataset_dir,))
    datasets = _generate_datasets(operation, operation_key, case_id, policy)
    case = _generate_case(operation, operation_key)
    envelope = {"schema_version": ASSET_SCHEMA_VERSION, "framework_version": __version__}
    dump_yaml(case_path, {**envelope, "cases": {case_id: case}})
    dump_yaml(dataset_path, {**envelope, "datasets": datasets})
    record_generated([case_path, dataset_path], "openapi_execution_artifact", workspace=workspace)
    return GeneratedArtifacts(case_path, dataset_path, case_id, list(datasets))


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
        if operation.request_media_type and media_type != "multipart/form-data":
            request.setdefault("headers", {})["Content-Type"] = operation.request_media_type

    return {
        "schema_version": ASSET_SCHEMA_VERSION,
        "description": operation.summary or operation.operation_id,
        "openapi": operation.identity.model_dump(mode="python"),
        "request": request,
        "unresolved_fields": [],
        "evidence_required_fields": [],
        "evidence": [],
    }


def _generate_datasets(
    operation: OpenApiOperation,
    operation_key: str,
    case_id: str,
    policy: dict[str, Any],
) -> dict[str, dict[str, Any]]:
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
        "evidence_required_fields": sorted(set(unresolved)),
        "evidence": [],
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
