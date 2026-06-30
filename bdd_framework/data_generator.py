"""Generate multidimensional API datasets from OpenAPI schemas."""

from typing import Any

from bdd_framework.openapi_index import OpenApiOperation, build_operation_index


def generate_datasets_from_openapi() -> dict[str, dict[str, Any]]:
    """Generate simple positive, negative, and boundary datasets from OpenAPI schemas."""
    generated: dict[str, dict[str, Any]] = {}
    for operation in build_operation_index():
        if not operation.request_schema:
            continue
        generated.update(_generate_operation_datasets(operation))
    return generated


def _generate_operation_datasets(operation: OpenApiOperation) -> dict[str, dict[str, Any]]:
    properties = operation.request_schema.get("properties", {})
    required = operation.request_schema.get("required", [])
    base = {
        name: _valid_value(name, schema)
        for name, schema in properties.items()
    }

    prefix = operation.operation_id
    datasets: dict[str, dict[str, Any]] = {
        f"{prefix}.openapi_positive": {
            "_method": "positive",
            "_source": "openapi_schema",
            **base,
        }
    }

    for field in required:
        missing = dict(base)
        missing.pop(field, None)
        datasets[f"{prefix}.missing_{field}"] = {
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
            datasets[f"{prefix}.empty_{field}"] = {
                "_method": "equivalence_empty",
                "_source": "openapi_schema",
                "_field": field,
                **empty,
            }

            if min_length > 0:
                min_boundary = dict(base)
                min_boundary[field] = "x" * min_length
                datasets[f"{prefix}.min_{field}"] = {
                    "_method": "boundary_min",
                    "_source": "openapi_schema",
                    "_field": field,
                    **min_boundary,
                }

            if max_length:
                max_boundary = dict(base)
                max_boundary[field] = "x" * int(max_length)
                datasets[f"{prefix}.max_{field}"] = {
                    "_method": "boundary_max",
                    "_source": "openapi_schema",
                    "_field": field,
                    **max_boundary,
                }

                over_boundary = dict(base)
                over_boundary[field] = "x" * (int(max_length) + 1)
                datasets[f"{prefix}.over_max_{field}"] = {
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
