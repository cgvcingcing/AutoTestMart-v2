"""OpenAPI loading and lightweight operation indexing."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openapi_spec_validator import validate
from openapi_spec_validator.validation.exceptions import OpenAPIValidationError

from bdd_framework.artifact_config import openapi_input_paths
from bdd_framework.paths import OPENAPI_DIR
from bdd_framework.yaml_utils import load_yaml


@dataclass
class OpenApiOperation:
    """A flattened OpenAPI operation."""

    openapi_file: str
    spec: dict[str, Any]
    operation_id: str
    method: str
    path: str
    tags: list[str]
    summary: str
    description: str
    parameters: list[dict[str, Any]]
    request_schema: dict[str, Any]
    response_schema: dict[str, Any]
    responses: dict[str, Any]

    def searchable_text(self) -> str:
        """Return lower-cased text used for simple matching."""
        parts = [
            self.operation_id,
            self.method,
            self.path,
            self.summary,
            self.description,
            " ".join(self.tags),
        ]
        return " ".join(part for part in parts if part).lower()

    def as_dict(self) -> dict[str, Any]:
        return {
            "openapi_file": self.openapi_file,
            "operation_id": self.operation_id,
            "method": self.method,
            "path": self.path,
            "tags": self.tags,
            "summary": self.summary,
            "description": self.description,
        }


def load_openapi_documents(directory: Path = OPENAPI_DIR) -> list[tuple[Path, dict[str, Any]]]:
    """Load and validate OpenAPI documents."""
    docs: list[tuple[Path, dict[str, Any]]] = []
    if not directory.exists():
        return docs

    for path in sorted(list(directory.glob("*.yaml")) + list(directory.glob("*.yml")) + list(directory.glob("*.json"))):
        spec = load_yaml(path)
        try:
            validate(spec)
        except OpenAPIValidationError:
            pass
        docs.append((path, spec))
    return docs


def load_configured_openapi_documents() -> list[tuple[Path, dict[str, Any]]]:
    """Load OpenAPI documents from configured file or directory paths."""
    docs: list[tuple[Path, dict[str, Any]]] = []
    for path in openapi_input_paths():
        if path.is_dir():
            docs.extend(load_openapi_documents(path))
            continue
        if not path.exists():
            raise FileNotFoundError(f"OpenAPI 输入不存在：{path}")
        spec = load_yaml(path)
        try:
            validate(spec)
        except OpenAPIValidationError:
            pass
        docs.append((path, spec))
    return docs


def build_operation_index(directory: Path = OPENAPI_DIR) -> list[OpenApiOperation]:
    """Build a flattened operation index from all OpenAPI specs."""
    operations: list[OpenApiOperation] = []
    docs = load_configured_openapi_documents() if directory == OPENAPI_DIR else load_openapi_documents(directory)
    for path, spec in docs:
        paths = spec.get("paths", {})
        for api_path, path_item in paths.items():
            if not isinstance(path_item, dict):
                continue
            for method, operation in path_item.items():
                if method.lower() not in {"get", "post", "put", "patch", "delete", "head", "options"}:
                    continue
                request_schema = _extract_request_schema(operation)
                operations.append(
                    OpenApiOperation(
                        openapi_file=str(path),
                        spec=spec,
                        operation_id=operation.get("operationId", f"{method}_{api_path}"),
                        method=method.upper(),
                        path=api_path,
                        tags=operation.get("tags", []),
                        summary=operation.get("summary", ""),
                        description=operation.get("description", ""),
                        parameters=_collect_parameters(path_item, operation),
                        request_schema=request_schema,
                        response_schema=_extract_response_schema(operation),
                        responses=operation.get("responses", {}),
                    )
                )
    return operations


def _collect_parameters(path_item: dict[str, Any], operation: dict[str, Any]) -> list[dict[str, Any]]:
    """Collect path-level and operation-level parameters."""
    collected: list[dict[str, Any]] = []
    collected.extend(path_item.get("parameters", []) or [])
    collected.extend(operation.get("parameters", []) or [])
    return collected


def _extract_request_schema(operation: dict[str, Any]) -> dict[str, Any]:
    content = operation.get("requestBody", {}).get("content", {})
    for media_type in ("application/json", "application/x-www-form-urlencoded", "multipart/form-data"):
        if media_type in content:
            return content[media_type].get("schema", {})
    return {}


def _extract_response_schema(operation: dict[str, Any]) -> dict[str, Any]:
    responses = operation.get("responses", {})
    for status_code in ("200", "201", "default"):
        response = responses.get(status_code)
        if not response:
            continue
        content = response.get("content", {})
        if "application/json" in content:
            return content["application/json"].get("schema", {})
    return {}
