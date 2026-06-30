"""Recursive OpenAPI schema validation for normalized API responses."""

from typing import Any


class SchemaValidationError(AssertionError):
    """Raised when a value does not match an OpenAPI schema."""


def validate_response_schema(result: dict[str, Any], schema: dict[str, Any], spec: dict[str, Any]) -> None:
    """Validate a normalized execution result response body against an OpenAPI schema."""
    if not schema:
        return
    _validate(result["response_body"], schema, spec, path="$")


def _validate(value: Any, schema: dict[str, Any], spec: dict[str, Any], path: str) -> None:
    schema = _resolve_schema(schema, spec)

    if "allOf" in schema:
        for index, item in enumerate(schema["allOf"]):
            _validate(value, item, spec, f"{path}.allOf[{index}]")
        return

    expected_type = schema.get("type")
    if expected_type == "object":
        if not isinstance(value, dict):
            raise SchemaValidationError(f"{path} 应为 object，实际为 {type(value).__name__}")
        for required_field in schema.get("required", []):
            if required_field not in value:
                raise SchemaValidationError(f"{path} 缺少必填字段：{required_field}")
        for field, field_schema in schema.get("properties", {}).items():
            if field in value:
                _validate(value[field], field_schema, spec, f"{path}.{field}")
        return

    if expected_type == "array":
        if not isinstance(value, list):
            raise SchemaValidationError(f"{path} 应为 array，实际为 {type(value).__name__}")
        item_schema = schema.get("items", {})
        for index, item in enumerate(value):
            _validate(item, item_schema, spec, f"{path}[{index}]")
        return

    if expected_type == "string":
        if not isinstance(value, str):
            raise SchemaValidationError(f"{path} 应为 string，实际为 {type(value).__name__}")
        return

    if expected_type == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            raise SchemaValidationError(f"{path} 应为 integer，实际为 {type(value).__name__}")
        return

    if expected_type == "number":
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise SchemaValidationError(f"{path} 应为 number，实际为 {type(value).__name__}")
        return

    if expected_type == "boolean":
        if not isinstance(value, bool):
            raise SchemaValidationError(f"{path} 应为 boolean，实际为 {type(value).__name__}")
        return


def _resolve_schema(schema: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    if "$ref" not in schema:
        return schema
    ref = schema["$ref"]
    if not ref.startswith("#/"):
        return schema
    current: Any = spec
    for part in ref[2:].split("/"):
        current = current[part]
    return current

