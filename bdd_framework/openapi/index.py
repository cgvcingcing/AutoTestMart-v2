"""Validated OpenAPI loading and globally unambiguous operation indexing."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from openapi_spec_validator import validate

from bdd_framework.domain import (
    OpenApiOperationIdentity,
    stable_generated_operation_id,
    stable_source_id,
)
from bdd_framework.config.workspace import WorkspaceConfig, load_workspace_config
from bdd_framework.infrastructure.yaml import load_yaml


HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}


class OpenApiIndexError(ValueError):
    """Raised when OpenAPI operations cannot be identified without ambiguity."""


class OpenApiGenerationSchemaError(ValueError):
    """Raised when generation encounters unsupported JSON Schema composition."""


@dataclass(frozen=True)
class OpenApiOperation:
    """A flattened, source-qualified OpenAPI operation."""

    openapi_file: str
    source_id: str
    spec: dict[str, Any]
    operation_id: str
    method: str
    path: str
    tags: list[str]
    summary: str
    description: str
    parameters: list[dict[str, Any]]
    request_schema: dict[str, Any]
    request_media_type: str
    request_content: dict[str, Any]
    response_schema: dict[str, Any]
    response_media_type: str
    responses: dict[str, Any]

    @property
    def identity(self) -> OpenApiOperationIdentity:
        return OpenApiOperationIdentity(
            source_id=self.source_id,
            operation_id=self.operation_id,
            method=self.method,
            path=self.path,
        )

    def searchable_text(self) -> str:
        parts = [
            self.source_id,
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
            "source_id": self.source_id,
            "openapi_file": self.openapi_file,
            "operation_id": self.operation_id,
            "method": self.method,
            "path": self.path,
            "tags": self.tags,
            "summary": self.summary,
            "description": self.description,
        }


def load_openapi_documents(directory: Path) -> list[tuple[Path, dict[str, Any]]]:
    """Load and validate every OpenAPI document below one declared directory."""
    if not directory.exists():
        return []
    paths = sorted(
        item
        for item in directory.rglob("*")
        if item.is_file() and item.suffix.lower() in {".yaml", ".yml", ".json"}
    )
    return [_load_document(path) for path in paths]


def load_configured_openapi_documents(
    workspace: WorkspaceConfig | None = None,
) -> list[tuple[Path, dict[str, Any]]]:
    """Load OpenAPI documents exclusively from configured external inputs."""
    docs: list[tuple[Path, dict[str, Any]]] = []
    seen: set[Path] = set()
    config = workspace or load_workspace_config()
    for path in config.openapi_inputs():
        records = load_openapi_documents(path) if path.is_dir() else [_load_document(path)]
        for record in records:
            resolved = record[0].resolve()
            if resolved not in seen:
                docs.append(record)
                seen.add(resolved)
    return docs


def build_operation_index(
    directory: Path | None = None,
    workspace: WorkspaceConfig | None = None,
) -> list[OpenApiOperation]:
    """Build a source-qualified operation index and reject duplicate identities."""
    config = workspace or (load_workspace_config() if directory is None else None)
    docs = load_configured_openapi_documents(config) if directory is None else load_openapi_documents(directory)
    source_root = config.input_root if config is not None else directory.resolve()
    operations: list[OpenApiOperation] = []
    per_source_operation_ids: dict[tuple[str, str], list[OpenApiOperationIdentity]] = {}
    full_identities: set[str] = set()

    for path, spec in docs:
        source_ref = _source_reference(path, source_root)
        source_id = stable_source_id(source_ref)
        paths = spec.get("paths", {}) or {}
        for api_path, path_item in paths.items():
            if not isinstance(path_item, dict):
                continue
            for method, raw_operation in path_item.items():
                if method.lower() not in HTTP_METHODS or not isinstance(raw_operation, dict):
                    continue
                operation_id = str(raw_operation.get("operationId") or "").strip()
                if not operation_id:
                    operation_id = stable_generated_operation_id(source_id, method, api_path)
                request_media_type, request_schema, request_content = _extract_request(raw_operation, spec)
                response_media_type, response_schema = _extract_response(raw_operation, spec)
                operation = OpenApiOperation(
                    openapi_file=str(path.resolve()),
                    source_id=source_id,
                    spec=spec,
                    operation_id=operation_id,
                    method=method.upper(),
                    path=api_path,
                    tags=list(raw_operation.get("tags", []) or []),
                    summary=str(raw_operation.get("summary", "")),
                    description=str(raw_operation.get("description", "")),
                    parameters=_collect_parameters(path_item, raw_operation, spec),
                    request_schema=request_schema,
                    request_media_type=request_media_type,
                    request_content=request_content,
                    response_schema=response_schema,
                    response_media_type=response_media_type,
                    responses=dict(raw_operation.get("responses", {}) or {}),
                )
                identity_key = operation.identity.key
                if identity_key in full_identities:
                    raise OpenApiIndexError(f"OpenAPI operation 身份重复：{identity_key}")
                full_identities.add(identity_key)
                per_source_operation_ids.setdefault((source_id, operation_id), []).append(operation.identity)
                operations.append(operation)

    duplicates = {
        key: values
        for key, values in per_source_operation_ids.items()
        if len(values) > 1
    }
    if duplicates:
        details = []
        for (source_id, operation_id), identities in sorted(duplicates.items()):
            locations = ", ".join(f"{item.method} {item.path}" for item in identities)
            details.append(f"{source_id}/{operation_id}: {locations}")
        raise OpenApiIndexError("同一 OpenAPI 来源内 operationId 必须唯一：\n- " + "\n- ".join(details))
    return operations


def operations_require_authentication(operations: Iterable[OpenApiOperation]) -> bool:
    """Return whether any indexed operation has an effective OpenAPI security requirement."""
    for operation in operations:
        raw_operation = (
            (operation.spec.get("paths", {}) or {})
            .get(operation.path, {})
            .get(operation.method.lower(), {})
        )
        if not isinstance(raw_operation, dict):
            continue
        security = (
            raw_operation["security"]
            if "security" in raw_operation
            else operation.spec.get("security")
        )
        if security:
            return True
    return False


def operations_by_id(
    operations: Iterable[OpenApiOperation],
    operation_id: str,
    source_id: str | None = None,
) -> list[OpenApiOperation]:
    return [
        operation
        for operation in operations
        if operation.operation_id == operation_id and (source_id is None or operation.source_id == source_id)
    ]


def require_operation(
    operations: Iterable[OpenApiOperation],
    identity: OpenApiOperationIdentity,
) -> OpenApiOperation:
    matches = [operation for operation in operations if operation.identity == identity]
    if not matches:
        raise OpenApiIndexError(f"不存在 OpenAPI operation：{identity.key}")
    if len(matches) > 1:
        raise OpenApiIndexError(f"OpenAPI operation 身份不唯一：{identity.key}")
    return matches[0]


def _load_document(path: Path) -> tuple[Path, dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"OpenAPI 输入不存在：{path}")
    spec = load_yaml(path)
    if not isinstance(spec, dict):
        raise OpenApiIndexError(f"OpenAPI 文档必须为对象：{path}")
    validate(spec)
    return path.resolve(), spec


def _source_reference(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.name


def _collect_parameters(
    path_item: dict[str, Any],
    operation: dict[str, Any],
    spec: dict[str, Any],
) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    collected.extend(_resolve_object(item, spec) for item in (path_item.get("parameters", []) or []))
    collected.extend(_resolve_object(item, spec) for item in (operation.get("parameters", []) or []))
    return [item for item in collected if isinstance(item, dict)]


def _extract_request(
    operation: dict[str, Any],
    spec: dict[str, Any],
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    request_body = _resolve_object(operation.get("requestBody", {}) or {}, spec)
    content = request_body.get("content", {}) if isinstance(request_body, dict) else {}
    if not isinstance(content, dict) or not content:
        return "", {}, {}
    media_type = _preferred_media_type(content)
    schema = content.get(media_type, {}).get("schema", {}) if media_type else {}
    return media_type, resolve_schema(schema, spec), content


def _extract_response(operation: dict[str, Any], spec: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    responses = operation.get("responses", {}) or {}
    for code in _ordered_response_codes(responses):
        response = responses.get(code, {}) or {}
        content = response.get("content", {}) if isinstance(response, dict) else {}
        if not isinstance(content, dict) or not content:
            continue
        media_type = _preferred_media_type(content)
        schema = content.get(media_type, {}).get("schema", {}) if media_type else {}
        return media_type, dict(schema) if isinstance(schema, dict) else {}
    return "", {}


def _ordered_response_codes(responses: dict[str, Any]) -> list[str]:
    def sort_key(value: Any) -> tuple[int, str]:
        text = str(value)
        if text.isdigit() and 200 <= int(text) < 300:
            return (0, text)
        if text.lower() == "default":
            return (2, text)
        return (1, text)

    return [str(item) for item in sorted(responses, key=sort_key)]


def _preferred_media_type(content: dict[str, Any]) -> str:
    media_types = list(content)
    for preferred in ("application/json", "application/x-www-form-urlencoded", "multipart/form-data"):
        if preferred in content:
            return preferred
    for media_type in media_types:
        if media_type.startswith("application/") and media_type.endswith("+json"):
            return media_type
    for media_type in media_types:
        if media_type.startswith("text/"):
            return media_type
    return media_types[0] if media_types else ""


def resolve_schema(
    schema: dict[str, Any],
    spec: dict[str, Any],
    _ref_stack: frozenset[str] | None = None,
    *,
    _truncate_recursive_refs: bool = False,
) -> dict[str, Any]:
    """Resolve the intentionally limited schema subset used for scaffold generation.

    Runtime request/response validation remains delegated to openapi-core. Generation
    supports local JSON Pointer references and deterministic ``allOf`` object merging;
    ambiguous or external composition fails explicitly instead of being guessed.
    Response indexing may retain a repeated local ``$ref`` as a recursion boundary;
    request scaffold generation remains strict so unresolved input shapes fail fast.
    """
    if not isinstance(schema, dict):
        return {}
    ref_stack = _ref_stack or frozenset()
    ref = schema.get("$ref")
    if isinstance(ref, str):
        if not ref.startswith("#/"):
            raise OpenApiGenerationSchemaError(f"生成阶段不支持外部 $ref：{ref}")
        if ref in ref_stack:
            if _truncate_recursive_refs:
                return {"$ref": ref}
            chain = " -> ".join([*sorted(ref_stack), ref])
            raise OpenApiGenerationSchemaError(f"生成阶段检测到循环 $ref：{chain}")
        ref_stack = ref_stack | {ref}
    resolved = _resolve_object(schema, spec)
    if not isinstance(resolved, dict):
        return {}
    unsupported = [key for key in ("oneOf", "anyOf", "discriminator") if key in resolved]
    if unsupported:
        raise OpenApiGenerationSchemaError(
            "生成阶段不推断歧义 Schema 组合：" + ", ".join(unsupported)
        )
    result: dict[str, Any] = {}
    all_of = resolved.get("allOf", []) or []
    if not isinstance(all_of, list) or any(not isinstance(component, dict) for component in all_of):
        raise OpenApiGenerationSchemaError("生成阶段要求 allOf 为对象数组")
    for component in all_of:
        result = _merge_generation_schema(
            result,
            resolve_schema(
                component,
                spec,
                ref_stack,
                _truncate_recursive_refs=_truncate_recursive_refs,
            ),
        )
    result = _merge_generation_schema(
        result,
        {key: value for key, value in resolved.items() if key != "allOf"},
    )
    if isinstance(result.get("properties"), dict):
        result["properties"] = {
            name: resolve_schema(
                value,
                spec,
                ref_stack,
                _truncate_recursive_refs=_truncate_recursive_refs,
            )
            if isinstance(value, dict)
            else value
            for name, value in result["properties"].items()
        }
    if isinstance(result.get("items"), dict):
        result["items"] = resolve_schema(
            result["items"],
            spec,
            ref_stack,
            _truncate_recursive_refs=_truncate_recursive_refs,
        )
    return result


def _merge_generation_schema(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Merge compositional object details needed to build an explicit-value scaffold."""
    merged = {**base, **overlay}
    base_required = base.get("required", []) or []
    overlay_required = overlay.get("required", []) or []
    if base_required or overlay_required:
        merged["required"] = list(dict.fromkeys([*base_required, *overlay_required]))

    base_properties = base.get("properties", {}) or {}
    overlay_properties = overlay.get("properties", {}) or {}
    if isinstance(base_properties, dict) and isinstance(overlay_properties, dict) and (
        base_properties or overlay_properties
    ):
        properties = dict(base_properties)
        for name, value in overlay_properties.items():
            current = properties.get(name)
            if isinstance(current, dict) and isinstance(value, dict):
                properties[name] = _merge_generation_schema(current, value)
            else:
                properties[name] = value
        merged["properties"] = properties
    return merged


def _resolve_object(value: Any, spec: dict[str, Any]) -> Any:
    if not isinstance(value, dict) or "$ref" not in value:
        return value
    ref = value["$ref"]
    if not isinstance(ref, str) or not ref.startswith("#/"):
        raise OpenApiGenerationSchemaError(f"生成阶段不支持外部或无效 $ref：{ref!r}")
    current: Any = spec
    for raw_part in ref[2:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if not isinstance(current, dict) or part not in current:
            raise OpenApiGenerationSchemaError(f"本地 $ref 不存在：{ref}")
        current = current[part]
    if isinstance(current, dict):
        return {**current, **{key: item for key, item in value.items() if key != "$ref"}}
    return current
