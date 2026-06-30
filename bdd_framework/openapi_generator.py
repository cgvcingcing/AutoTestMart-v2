"""Generate executable feature/case/dataset files from OpenAPI operations."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bdd_framework.artifact_config import output_case_dir, output_dataset_dir, output_feature_dir
from bdd_framework.openapi_index import OpenApiOperation, build_operation_index
from bdd_framework.yaml_utils import dump_yaml


@dataclass
class GeneratedArtifacts:
    """Paths generated for an OpenAPI operation."""

    feature_path: Path
    case_path: Path
    dataset_path: Path
    case_id: str
    dataset_ids: list[str]


def generate_from_openapi(
    operation_id: str | None = None,
    feature_dir: Path | None = None,
    case_dir: Path | None = None,
    dataset_dir: Path | None = None,
) -> list[GeneratedArtifacts]:
    """Generate feature, case, and dataset files for OpenAPI operations."""
    feature_dir = feature_dir or output_feature_dir()
    case_dir = case_dir or output_case_dir()
    dataset_dir = dataset_dir or output_dataset_dir()
    artifacts: list[GeneratedArtifacts] = []
    operations = build_operation_index()
    for operation in operations:
        if operation_id and operation.operation_id != operation_id:
            continue
        artifacts.append(_generate_operation(operation, feature_dir, case_dir, dataset_dir))
    return artifacts


def _generate_operation(
    operation: OpenApiOperation,
    feature_dir: Path,
    case_dir: Path,
    dataset_dir: Path,
) -> GeneratedArtifacts:
    slug = _slug(operation.operation_id)
    case_id = f"openapi.{slug}"
    case_path = case_dir / f"openapi_{slug}_cases.yaml"
    dataset_path = dataset_dir / f"openapi_{slug}_datasets.yaml"
    feature_path = feature_dir / f"{slug}.feature"

    datasets = _generate_datasets(operation)
    dataset_ids = list(datasets.keys())
    case = _generate_case(operation, case_id)
    feature = _generate_feature(operation, case_id, datasets)

    dump_yaml(case_path, {"cases": {case_id: case}})
    dump_yaml(dataset_path, {"datasets": datasets})
    feature_path.parent.mkdir(parents=True, exist_ok=True)
    feature_path.write_text(feature, encoding="utf-8")

    return GeneratedArtifacts(feature_path, case_path, dataset_path, case_id, dataset_ids)


def _generate_case(operation: OpenApiOperation, case_id: str) -> dict[str, Any]:
    request = {
        "method": operation.method,
        "url": f"{{{{ base_url }}}}{operation.path}",
    }

    headers = _parameter_template(operation, "header")
    if headers:
        request["headers"] = headers

    query = _parameter_template(operation, "query")
    if query:
        request["params"] = query

    path_params = _parameter_template(operation, "path")
    if path_params:
        request["path_params"] = path_params

    if operation.request_schema:
        request["json"] = _schema_template(operation.request_schema)

    case: dict[str, Any] = {
        "description": operation.summary or operation.operation_id,
        "openapi": {
            "operation_id": operation.operation_id,
            "method": operation.method,
            "path": operation.path,
            "source": operation.openapi_file,
        },
        "request": request,
        "assert": {
            "status_code": "{{ expected_status_code }}",
        },
        "schema_assert": {
            "status_code": "{{ expected_status_code }}",
            "response_schema": operation.response_schema,
        },
    }

    return case


def _generate_datasets(operation: OpenApiOperation) -> dict[str, dict[str, Any]]:
    slug = _slug(operation.operation_id)
    base = {
        "expected_status_code": 200,
    }
    base.update(_valid_parameter_values(operation))
    base.update(_valid_body_values(operation.request_schema))

    datasets: dict[str, dict[str, Any]] = {
        f"openapi.{slug}.positive": {
            "_method": "positive",
            "_source": "openapi_auto",
            **base,
        }
    }

    for parameter in operation.parameters:
        name = parameter.get("name")
        if not name:
            continue
        if parameter.get("in") == "path":
            continue
        empty = dict(base)
        empty[name] = ""
        datasets[f"openapi.{slug}.empty_{name}"] = {
            "_method": "equivalence_empty",
            "_source": "openapi_auto",
            "_field": name,
            **empty,
        }
        if parameter.get("required"):
            missing = dict(base)
            missing.pop(name, None)
            missing["expected_status_code"] = 400
            datasets[f"openapi.{slug}.missing_{name}"] = {
                "_method": "negative_required",
                "_source": "openapi_auto",
                "_field": name,
                **missing,
            }

    for field, schema in operation.request_schema.get("properties", {}).items():
        if schema.get("type") == "string":
            empty = dict(base)
            empty[field] = ""
            datasets[f"openapi.{slug}.empty_{field}"] = {
                "_method": "equivalence_empty",
                "_source": "openapi_auto",
                "_field": field,
                **empty,
            }

    return datasets


def _generate_feature(operation: OpenApiOperation, case_id: str, datasets: dict[str, dict[str, Any]]) -> str:
    examples = "\n".join(
        f"      | {dataset_id} | {dataset.get('expected_status_code', 200)} |"
        for dataset_id, dataset in datasets.items()
    )
    title = operation.summary or operation.operation_id
    return f"""# language: zh-CN
@ai-generated @api @openapi @{_slug(operation.operation_id)}
功能: {title} 接口自动化
  为了验证 OpenAPI operation {operation.operation_id}
  作为接口自动化执行者
  我希望系统能按 OpenAPI 参数化数据执行并校验响应

  @REQ-OPENAPI-{_slug(operation.operation_id).upper()} @scenario @openapi-generated
  场景大纲: {title} 参数化执行成功
    当 使用数据集 "<dataset_id>" 执行接口用例 "{case_id}"
    那么 响应状态码应为 <status_code>
    并且 响应体应符合 OpenAPI schema

    例子:
      | dataset_id | status_code |
{examples}
"""


def _parameter_template(operation: OpenApiOperation, location: str) -> dict[str, str]:
    values = {}
    for parameter in operation.parameters:
        if parameter.get("in") == location:
            name = parameter.get("name")
            values[name] = f"{{{{ {name} }}}}"
    return values


def _schema_template(schema: dict[str, Any]) -> dict[str, str]:
    return {
        name: f"{{{{ {name} }}}}"
        for name in schema.get("properties", {})
    }


def _valid_parameter_values(operation: OpenApiOperation) -> dict[str, Any]:
    values = {}
    for parameter in operation.parameters:
        name = parameter.get("name")
        if not name:
            continue
        values[name] = _valid_value(name, parameter.get("schema", {}))
    return values


def _valid_body_values(schema: dict[str, Any]) -> dict[str, Any]:
    return {
        name: _valid_value(name, prop_schema)
        for name, prop_schema in schema.get("properties", {}).items()
    }


def _valid_value(name: str, schema: dict[str, Any]) -> Any:
    if "example" in schema:
        return schema["example"]
    if "enum" in schema and schema["enum"]:
        return schema["enum"][0]
    if name in {"platform", "terminal"}:
        return "APP"
    if name in {"username", "account", "phone"}:
        return "test_user"
    if name == "password":
        return "test_password"
    schema_type = schema.get("type")
    if schema_type == "integer":
        return int(schema.get("minimum", 1))
    if schema_type == "number":
        return float(schema.get("minimum", 1))
    if schema_type == "boolean":
        return True
    if schema_type == "array":
        return []
    if schema_type == "object":
        return {}
    min_length = int(schema.get("minLength", 1))
    return "x" * max(min_length, 1)


def _resolve_ref(ref: str, spec: dict[str, Any]) -> dict[str, Any]:
    if not ref.startswith("#/"):
        return {}
    current: Any = spec
    for part in ref[2:].split("/"):
        current = current[part]
    return current


def _slug(value: str) -> str:
    result = []
    for char in value.lower():
        if char.isalnum():
            result.append(char)
        else:
            result.append("_")
    return "".join(result).strip("_")
