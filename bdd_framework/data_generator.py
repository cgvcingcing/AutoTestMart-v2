"""Generate multidimensional API datasets from OpenAPI schemas."""

from typing import Any

from bdd_framework.openapi_index import OpenApiOperation, build_operation_index
from bdd_framework.openapi_naming import build_operation_key_map, field_key, operation_identity


def generate_datasets_from_openapi() -> dict[str, dict[str, Any]]:
    """Generate simple positive, negative, and boundary datasets from OpenAPI schemas."""
    generated: dict[str, dict[str, Any]] = {}
    operations = build_operation_index()
    operation_keys = build_operation_key_map(operations)
    for operation in operations:
        if not operation.request_schema:
            continue
        generated.update(_generate_operation_datasets(operation, operation_keys[operation_identity(operation)]))
    return generated


def _generate_operation_datasets(operation: OpenApiOperation, operation_key: str) -> dict[str, dict[str, Any]]:
    properties = operation.request_schema.get("properties", {})
    required = operation.request_schema.get("required", [])
    base = {
        name: _valid_value(name, schema)
        for name, schema in properties.items()
    }

    prefix = f"api.{operation_key}"
    datasets: dict[str, dict[str, Any]] = {
        f"{prefix}.positive": {
            "title": f"{operation.summary or operation.operation_id} 正向用例",
            "purpose": "验证接口使用 OpenAPI schema 生成的正向数据可正常执行",
            "coverage": "positive",
            "input_summary": _input_summary(base),
            "expected_result": "HTTP 200",
            "_method": "positive",
            "_source": "openapi_schema",
            **base,
        }
    }

    for field in required:
        missing = dict(base)
        missing.pop(field, None)
        datasets[f"{prefix}.missing_{field_key(field)}"] = {
            "title": f"缺少 {field}",
            "purpose": f"验证缺少必填字段 {field} 时接口响应符合预期",
            "coverage": "negative_required",
            "input_summary": _input_summary(missing),
            "expected_result": "按接口定义校验必填字段",
            "_method": "negative_required",
            "_source": "openapi_schema",
            "_field": field,
            **missing,
        }

    for field, schema in properties.items():
        if schema.get("type") == "string":
            min_length = int(schema.get("minLength", 0))
            max_length = schema.get("maxLength")

            empty = dict(base)
            empty[field] = ""
            datasets[f"{prefix}.empty_{field_key(field)}"] = {
                "title": f"{field} 为空",
                "purpose": f"验证 {field} 为空时接口响应符合预期",
                "coverage": "equivalence_empty",
                "input_summary": _input_summary(empty),
                "expected_result": "按接口定义校验空值",
                "_method": "equivalence_empty",
                "_source": "openapi_schema",
                "_field": field,
                **empty,
            }

            if min_length > 0:
                min_boundary = dict(base)
                min_boundary[field] = "x" * min_length
                datasets[f"{prefix}.min_{field_key(field)}"] = {
                    "title": f"{field} 最小长度边界",
                    "purpose": f"验证 {field} 取最小长度时接口响应符合预期",
                    "coverage": "boundary_min",
                    "input_summary": _input_summary(min_boundary),
                    "expected_result": "按接口定义校验最小边界",
                    "_method": "boundary_min",
                    "_source": "openapi_schema",
                    "_field": field,
                    **min_boundary,
                }

            if max_length:
                max_boundary = dict(base)
                max_boundary[field] = "x" * int(max_length)
                datasets[f"{prefix}.max_{field_key(field)}"] = {
                    "title": f"{field} 最大长度边界",
                    "purpose": f"验证 {field} 取最大长度时接口响应符合预期",
                    "coverage": "boundary_max",
                    "input_summary": _input_summary(max_boundary),
                    "expected_result": "按接口定义校验最大边界",
                    "_method": "boundary_max",
                    "_source": "openapi_schema",
                    "_field": field,
                    **max_boundary,
                }

                over_boundary = dict(base)
                over_boundary[field] = "x" * (int(max_length) + 1)
                datasets[f"{prefix}.over_max_{field_key(field)}"] = {
                    "title": f"{field} 超过最大长度",
                    "purpose": f"验证 {field} 超过最大长度时接口响应符合预期",
                    "coverage": "negative_boundary",
                    "input_summary": _input_summary(over_boundary),
                    "expected_result": "按接口定义校验越界值",
                    "_method": "negative_boundary",
                    "_source": "openapi_schema",
                    "_field": field,
                    **over_boundary,
                }

    return datasets


def _valid_value(name: str, schema: dict[str, Any]) -> Any:
    if "example" in schema:
        return schema["example"]
    if name in {"username", "account", "phone"}:
        return "test_user"
    if name == "password":
        return "test_password"
    if schema.get("type") == "integer":
        return int(schema.get("minimum", 1))
    if schema.get("type") == "number":
        return float(schema.get("minimum", 1))
    if schema.get("type") == "boolean":
        return True
    if schema.get("type") == "array":
        return []
    if schema.get("type") == "object":
        return {}
    min_length = int(schema.get("minLength", 1))
    return "x" * max(min_length, 1)


def _input_summary(values: dict[str, Any]) -> str:
    return "; ".join(f"{key}={value!r}" for key, value in values.items()) if values else "无输入参数"
