"""OpenAPI request/response validation backed by openapi-core."""

from pathlib import Path

from openapi_core import OpenAPI
from openapi_core.contrib.requests import RequestsOpenAPIRequest, RequestsOpenAPIResponse

from bdd_framework.domain import OpenApiOperationIdentity
from bdd_framework.config.workspace import WorkspaceConfig
from bdd_framework.openapi.index import build_operation_index, require_operation


class OpenApiRuntimeValidationError(AssertionError):
    pass


def validate_execution(
    identity: OpenApiOperationIdentity,
    response,
    *,
    workspace: WorkspaceConfig | None = None,
) -> None:
    """Validate prepared request and received response against the exact operation source."""
    operation = require_operation(build_operation_index(workspace=workspace), identity)
    source = Path(operation.openapi_file)
    api = OpenAPI.from_dict(operation.spec, base_uri=source.as_uri())
    request = RequestsOpenAPIRequest(response.request)
    wrapped_response = RequestsOpenAPIResponse(response)
    try:
        api.validate_apicall_request(request)
        api.validate_apicall_response(request, wrapped_response)
    except Exception as exc:
        raise OpenApiRuntimeValidationError(f"OpenAPI operation 校验失败 [{identity.key}]：{exc}") from exc
