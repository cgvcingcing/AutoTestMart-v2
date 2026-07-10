"""Generate executable feature/case/dataset files from OpenAPI operations."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bdd_framework.artifact_config import output_case_dir, output_dataset_dir, output_feature_dir
from bdd_framework.generation_manifest import record_generated
from bdd_framework.openapi_index import OpenApiOperation, build_operation_index
from bdd_framework.openapi_naming import build_operation_key_map, field_key, operation_identity
from bdd_framework.yaml_utils import dump_yaml


@dataclass
class GeneratedArtifacts:
    """Paths generated for an OpenAPI operation."""

    feature_path: Path | None
    case_path: Path
    dataset_path: Path
    case_id: str
    dataset_ids: list[str]


def generate_from_openapi(
    operation_id: str | None = None,
    feature_dir: Path | None = None,
    case_dir: Path | None = None,
    dataset_dir: Path | None = None,
    include_features: bool = False,
) -> list[GeneratedArtifacts]:
    """Generate execution assets for OpenAPI operations.

    Business pipelines set ``include_features=False`` because executable
    Features must be compiled from confirmed scenario bindings, not directly
    from every operation in the API specification.
    """
    feature_dir = feature_dir or output_feature_dir()
    case_dir = case_dir or output_case_dir()
    dataset_dir = dataset_dir or output_dataset_dir()
    artifacts: list[GeneratedArtifacts] = []
    operations = build_operation_index()
    operation_keys = build_operation_key_map(operations)
    for operation in operations:
        if operation_id and operation.operation_id != operation_id:
            continue
        operation_key = operation_keys[operation_identity(operation)]
        artifacts.append(
            _generate_operation(
                operation,
                operation_key,
                feature_dir,
                case_dir,
                dataset_dir,
                include_features=include_features,
            )
        )
    return artifacts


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

    datasets = _generate_datasets(operation, operation_key)
    dataset_ids = list(datasets.keys())
    case = _generate_case(operation, case_id, operation_key)

    dump_yaml(case_path, {"cases": {case_id: case}})
    dump_yaml(dataset_path, {"datasets": datasets})
    generated_paths = [case_path, dataset_path]
    if feature_path is not None:
        feature_path.parent.mkdir(parents=True, exist_ok=True)
        feature_path.write_text(_generate_feature(operation, case_id, operation_key, datasets), encoding="utf-8")
        generated_paths.insert(0, feature_path)
    record_generated(generated_paths, "openapi_execution_artifact")

    return GeneratedArtifacts(feature_path, case_path, dataset_path, case_id, dataset_ids)


def _generate_case(operation: OpenApiOperation, case_id: str, operation_key: str) -> dict[str, Any]:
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
            "operation_key": operation_key,
            "operation_id": operation.operation_id,
            "method": operation.method,
            "path": operation.path,
            "source": operation.openapi_file,
            "response_schema": operation.response_schema,
        },
        "request": request,
    }

    return case


def _generate_datasets(operation: OpenApiOperation, operation_key: str) -> dict[str, dict[str, Any]]:
    base = {
        "expected_status_code": 200,
    }
    base.update(_valid_parameter_values(operation))
    base.update(_valid_body_values(operation.request_schema))

    datasets: dict[str, dict[str, Any]] = {
        f"api.{operation_key}.positive": {
            "title": f"{operation.summary or operation.operation_id} 正向用例",
            "purpose": "验证接口使用自动生成的正向数据可正常执行",
            "coverage": "positive",
            "input_summary": _input_summary(base),
            "expected_result": _expected_result(base["expected_status_code"]),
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
        datasets[f"api.{operation_key}.empty_{field_key(name)}"] = {
            "title": f"{name} 为空",
            "purpose": f"验证 {name} 为空时接口响应符合预期",
            "coverage": "equivalence_empty",
            "input_summary": _input_summary(empty),
            "expected_result": _expected_result(empty["expected_status_code"]),
            "_method": "equivalence_empty",
            "_source": "openapi_auto",
            "_field": name,
            **empty,
        }
        if parameter.get("required"):
            missing = dict(base)
            missing.pop(name, None)
            missing["expected_status_code"] = 400
            datasets[f"api.{operation_key}.missing_{field_key(name)}"] = {
                "title": f"缺少 {name}",
                "purpose": f"验证缺少必填参数 {name} 时接口响应符合预期",
                "coverage": "negative_required",
                "input_summary": _input_summary(missing),
                "expected_result": _expected_result(missing["expected_status_code"]),
                "_method": "negative_required",
                "_source": "openapi_auto",
                "_field": name,
                **missing,
            }

    for field, schema in operation.request_schema.get("properties", {}).items():
        if schema.get("type") == "string":
            empty = dict(base)
            empty[field] = ""
            datasets[f"api.{operation_key}.empty_{field_key(field)}"] = {
                "title": f"{field} 为空",
                "purpose": f"验证 {field} 为空时接口响应符合预期",
                "coverage": "equivalence_empty",
                "input_summary": _input_summary(empty),
                "expected_result": _expected_result(empty["expected_status_code"]),
                "_method": "equivalence_empty",
                "_source": "openapi_auto",
                "_field": field,
                **empty,
            }

    return datasets


def _generate_feature(
    operation: OpenApiOperation,
    case_id: str,
    operation_key: str,
    datasets: dict[str, dict[str, Any]],
) -> str:
    examples = "\n".join(
        "      | {case_id} | {title} | {dataset_id} | {input_summary} | {expected_result} | {coverage} | {status_code} |".format(
            case_id=_table_cell(case_id),
            title=_table_cell(dataset.get("title", "")),
            dataset_id=_table_cell(dataset_id),
            input_summary=_table_cell(dataset.get("input_summary", "")),
            expected_result=_table_cell(dataset.get("expected_result", "")),
            coverage=_table_cell(dataset.get("coverage", dataset.get("_method", ""))),
            status_code=_table_cell(dataset.get("expected_status_code", 200)),
        )
        for dataset_id, dataset in datasets.items()
    )
    title = operation.summary or operation.operation_id
    return f"""# language: zh-CN
@ai-generated @api @openapi @{operation_key}
功能: {title} 接口自动化
  为了验证 OpenAPI operation {operation.operation_id}
  作为接口自动化执行者
  我希望系统能按 OpenAPI 参数化数据执行并校验响应

  @REQ-OPENAPI-{operation_key.upper()} @scenario @openapi-generated
  场景大纲: {title} 参数化执行成功
    当 使用数据集 "<dataset_id>" 执行接口用例 "{case_id}"
    那么 响应状态码应为 <status_code>
    并且 响应体应符合 OpenAPI schema

    例子:
      | case_id | title | dataset_id | input_summary | expected_result | coverage | status_code |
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


def _input_summary(values: dict[str, Any]) -> str:
    pairs = []
    for key, value in values.items():
        if key == "expected_status_code":
            continue
        pairs.append(f"{key}={value!r}")
    return "; ".join(pairs) if pairs else "无输入参数"


def _expected_result(status_code: Any) -> str:
    return f"HTTP {status_code}"


def _table_cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def _resolve_ref(ref: str, spec: dict[str, Any]) -> dict[str, Any]:
    if not ref.startswith("#/"):
        return {}
    current: Any = spec
    for part in ref[2:].split("/"):
        current = current[part]
    return current
