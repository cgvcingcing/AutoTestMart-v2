"""OpenAPI request/response validation backed by openapi-core."""

from copy import deepcopy
from pathlib import Path
from typing import Any

from openapi_core import OpenAPI
from openapi_core.contrib.requests import RequestsOpenAPIRequest, RequestsOpenAPIResponse

from bdd_framework.domain import OpenApiOperationIdentity
from bdd_framework.config.workspace import WorkspaceConfig, load_workspace_config
from bdd_framework.openapi.index import build_operation_index, require_operation


class OpenApiRuntimeValidationError(AssertionError):
    pass


class OpenApiRuntimeValidator:
    """Run-scoped OpenAPI index and validator cache."""

    def __init__(self, workspace: WorkspaceConfig | None = None):
        self.workspace = workspace or load_workspace_config()
        self.operations = build_operation_index(workspace=self.workspace)
        self._apis: dict[Path, OpenAPI] = {}

    def validate(self, identity: OpenApiOperationIdentity, response) -> None:
        operation = require_operation(self.operations, identity)
        source = Path(operation.openapi_file)
        api = self._apis.get(source)
        if api is None:
            api = OpenAPI.from_dict(
                _runtime_compatible_spec(
                    operation.spec,
                    self.workspace.openapi_compatibility(),
                ),
                base_uri=source.as_uri(),
            )
            self._apis[source] = api
        request = RequestsOpenAPIRequest(response.request)
        wrapped_response = RequestsOpenAPIResponse(response)
        try:
            api.validate_apicall_request(request)
            api.validate_apicall_response(request, wrapped_response)
        except Exception as exc:
            raise OpenApiRuntimeValidationError(
                f"OpenAPI operation 校验失败 [{identity.key}]：{exc}"
            ) from exc


def validate_execution(
    identity: OpenApiOperationIdentity,
    response,
    *,
    workspace: WorkspaceConfig | None = None,
    validator: OpenApiRuntimeValidator | None = None,
) -> None:
    """Validate prepared request and received response against the exact operation source."""
    runtime_validator = validator or OpenApiRuntimeValidator(workspace)
    runtime_validator.validate(identity, response)


def _runtime_compatible_spec(
    spec: dict[str, Any],
    compatibility: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Normalize common Spring/Swagger placeholder schemas for runtime validation.

    Generated contracts frequently describe ``java.time.Instant`` as an object and
    generic Java ``Object``/``T`` placeholders as object-only schemas. The wire
    representation is respectively an RFC 3339 string and an unconstrained JSON
    value. Normalizing only these explicit generator placeholders keeps authored
    business schemas strict while allowing validation against the actual protocol.
    """
    normalized = deepcopy(spec)
    policy = {
        "spring_generated": "disabled",
        "java_generator_placeholders": False,
        "nullable_properties": [],
        **(compatibility or {}),
    }
    schemas = normalized.get("components", {}).get("schemas", {})
    if not isinstance(schemas, dict):
        return normalized
    if policy["java_generator_placeholders"]:
        for name, schema in schemas.items():
            if not isinstance(schema, dict):
                continue
            external_docs = schema.get("externalDocs", {})
            if not isinstance(external_docs, dict) or external_docs.get("description") != "external package":
                continue
            url = str(external_docs.get("url", ""))
            if name == "Instant" and url == "java.time":
                schemas[name] = {"type": "string", "format": "date-time"}
            elif name in {"Object", "T"} and url in {"java.lang", ""}:
                schemas[name] = {}
    if policy["spring_generated"] == "enabled":
        _normalize_spring_optional_nullability(
            schemas,
            {str(item) for item in policy.get("nullable_properties", [])},
        )
    return normalized


def _normalize_spring_optional_nullability(
    schemas: dict[str, Any],
    nullable_properties: set[str],
) -> None:
    """Accept nulls emitted for optional fields by Spring/Jackson contracts.

    Some Spring-generated OpenAPI 3.0 documents omit ``nullable`` for Java
    reference properties even though Jackson serializes absent values as JSON
    null. Required properties remain strict, and non-null values still undergo
    their declared type/enum validation.
    """
    for schema_name, schema in schemas.items():
        if not isinstance(schema, dict):
            continue
        properties = schema.get("properties")
        if not isinstance(properties, dict):
            continue
        required = set(schema.get("required") or [])
        for property_name, property_schema in properties.items():
            if f"{schema_name}.{property_name}" not in nullable_properties:
                continue
            if property_name in required or not isinstance(property_schema, dict):
                continue
            ref = property_schema.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
                properties[property_name] = {
                    "allOf": [{"$ref": ref}],
                    "nullable": True,
                }
            else:
                property_schema["nullable"] = True
