from __future__ import annotations

from pathlib import Path

import pytest
from openapi_spec_validator.validation.exceptions import OpenAPIValidationError

from bdd_framework.openapi.generator import generate_from_openapi
from bdd_framework.openapi.index import (
    OpenApiGenerationSchemaError,
    build_operation_index,
    load_openapi_documents,
    resolve_schema,
)
from bdd_framework.config.workspace import configure_workspace, load_workspace_config
from bdd_framework.infrastructure.yaml import load_yaml
from bdd_framework.application.contract_runner import build_command, printable_command
from bdd_framework.openapi.runtime import _runtime_compatible_spec


def test_invalid_openapi_fails_fast(tmp_path):
    (tmp_path / "invalid.yaml").write_text(
        """openapi: 3.0.3
info:
  title: Invalid
paths: []
""",
        encoding="utf-8",
    )

    with pytest.raises(OpenAPIValidationError):
        load_openapi_documents(tmp_path)


def test_spring_generated_optional_properties_accept_null_without_weakening_required_fields():
    spec = {
        "openapi": "3.0.1",
        "info": {"title": "fixture", "version": "", "description": "Spring Profile: default"},
        "components": {
            "schemas": {
                "ErrorCode": {"type": "string", "enum": ["FAILED"]},
                "Result": {
                    "type": "object",
                    "required": ["status"],
                    "properties": {
                        "status": {"type": "string"},
                        "message": {"type": "string"},
                        "errorCode": {"$ref": "#/components/schemas/ErrorCode"},
                    },
                },
                "RequiredResult": {
                    "type": "object",
                    "required": ["errorCode"],
                    "properties": {
                        "errorCode": {"$ref": "#/components/schemas/ErrorCode"},
                    },
                },
            }
        },
    }

    normalized = _runtime_compatible_spec(
        spec,
        {
            "spring_generated": "enabled",
            "java_generator_placeholders": False,
            "nullable_properties": ["Result.message", "Result.errorCode"],
        },
    )

    assert "nullable" not in normalized["components"]["schemas"]["Result"]["properties"]["status"]
    assert normalized["components"]["schemas"]["Result"]["properties"]["message"]["nullable"] is True
    assert normalized["components"]["schemas"]["Result"]["properties"]["errorCode"] == {
        "allOf": [{"$ref": "#/components/schemas/ErrorCode"}],
        "nullable": True,
    }
    assert normalized["components"]["schemas"]["RequiredResult"]["properties"]["errorCode"] == {
        "$ref": "#/components/schemas/ErrorCode"
    }
    assert normalized["components"]["schemas"]["ErrorCode"] == {
        "type": "string",
        "enum": ["FAILED"],
    }

    disabled = _runtime_compatible_spec(
        spec,
        {
            "spring_generated": "disabled",
            "java_generator_placeholders": False,
            "nullable_properties": [],
        },
    )
    assert "nullable" not in disabled["components"]["schemas"]["Result"]["properties"]["message"]
    assert disabled["components"]["schemas"]["Result"]["properties"]["errorCode"] == {
        "$ref": "#/components/schemas/ErrorCode"
    }


def test_recursive_schema_resolution_fails_explicitly():
    spec = {
        "components": {
            "schemas": {
                "Node": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "children": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/Node"},
                        },
                    },
                }
            }
        }
    }

    with pytest.raises(OpenApiGenerationSchemaError, match="循环"):
        resolve_schema({"$ref": "#/components/schemas/Node"}, spec)


def test_recursive_response_schema_is_truncated_for_operation_index(workspace_factory):
    roots = workspace_factory(openapi="""openapi: 3.0.3
info: {title: Recursive response, version: 1.0.0}
paths:
  /tree:
    get:
      operationId: getTree
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: {$ref: '#/components/schemas/Node'}
components:
  schemas:
    Node:
      type: object
      properties:
        name: {type: string}
        children:
          type: array
          items: {$ref: '#/components/schemas/Node'}
""")

    operation = build_operation_index(roots["openapi"])[0]

    assert operation.response_schema == {"$ref": "#/components/schemas/Node"}


def test_response_one_of_does_not_block_operation_index(workspace_factory):
    roots = workspace_factory(openapi="""openapi: 3.0.3
info: {title: Polymorphic response, version: 1.0.0}
paths:
  /result:
    get:
      operationId: getResult
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema:
                oneOf:
                  - {type: string}
                  - {type: integer}
""")

    operation = build_operation_index(roots["openapi"])[0]

    assert "oneOf" in operation.response_schema


def test_generation_schema_resolves_json_pointer_escapes():
    spec = {
        "components": {
            "schemas": {
                "path/name": {"type": "string"},
                "tilde~name": {"type": "integer"},
            }
        }
    }

    assert resolve_schema({"$ref": "#/components/schemas/path~1name"}, spec) == {"type": "string"}
    assert resolve_schema({"$ref": "#/components/schemas/tilde~0name"}, spec) == {"type": "integer"}


@pytest.mark.parametrize(
    "schema",
    [
        {"$ref": "other.yaml#/components/schemas/User"},
        {"oneOf": [{"type": "string"}, {"type": "integer"}]},
        {"anyOf": [{"type": "string"}, {"type": "null"}]},
        {"discriminator": {"propertyName": "kind"}, "type": "object"},
    ],
)
def test_generation_schema_rejects_unsupported_composition(schema):
    with pytest.raises(OpenApiGenerationSchemaError):
        resolve_schema(schema, {})


def test_generation_schema_rejects_missing_json_pointer():
    with pytest.raises(OpenApiGenerationSchemaError, match="不存在"):
        resolve_schema({"$ref": "#/components/schemas/Missing"}, {"components": {"schemas": {}}})


def test_generated_case_contains_metadata_but_no_implicit_assertions(workspace_factory):
    workspace_factory()
    configure_workspace()
    config = load_workspace_config()
    artifacts = generate_from_openapi()
    case = load_yaml(artifacts[0].case_path)["cases"][artifacts[0].case_id]

    assert not hasattr(artifacts[0], "feature_path")
    assert "assert" not in case
    assert "schema_assert" not in case
    assert set(case["openapi"]) == {"source_id", "operation_id", "method", "path"}
    assert case["openapi"]["operation_id"] == "getPing"
    assert case["openapi"]["method"] == "GET"
    assert case["openapi"]["path"] == "/ping"

    for artifact in artifacts:
        artifact.case_path.unlink(missing_ok=True)
        artifact.dataset_path.unlink(missing_ok=True)
    if config.generated_root.exists():
        import shutil

        shutil.rmtree(config.generated_root)


def test_schemathesis_4_command_uses_url_and_machine_readable_report(tmp_path):
    command = build_command(
        "schemathesis",
        tmp_path / "api.yaml",
        "https://api-user:api-password@example.test?token=url-secret&visible=yes",
        "all",
        tmp_path / "result.ndjson",
        headers={"Authorization": "Bearer real-secret", "X-Tenant": "demo"},
    )

    assert "--url" in command
    assert "--base-url" not in command
    assert command[command.index("--report") + 1] == "ndjson"
    assert "--report-ndjson-path" in command
    assert "Authorization:Bearer real-secret" in command
    printable = printable_command(command)
    assert "real-secret" not in printable
    assert "api-user" not in printable
    assert "api-password" not in printable
    assert "url-secret" not in printable
    assert "Authorization:***REDACTED***" in printable
    assert "visible=yes" in printable


def test_openapi_refs_media_types_nested_values_and_success_codes(workspace_factory):
    roots = workspace_factory(openapi="""openapi: 3.0.3
info: {title: Complex, version: 1.0.0}
paths:
  /users:
    post:
      operationId: createUser
      requestBody: {$ref: '#/components/requestBodies/CreateUser'}
      responses:
        '201': {$ref: '#/components/responses/UserCreated'}
  /login:
    post:
      operationId: login
      requestBody:
        content:
          application/x-www-form-urlencoded:
            schema: {$ref: '#/components/schemas/Login'}
      responses: {'204': {description: Logged in}}
  /upload:
    post:
      operationId: uploadFile
      parameters:
        - in: query
          name: attachment
          schema: {type: string, format: binary}
        - in: query
          name: tenant
          schema: {type: string, example: demo}
      requestBody:
        content:
          multipart/form-data:
            schema: {$ref: '#/components/schemas/Upload'}
      responses: {'202': {description: Accepted}}
  /items/{itemId}:
    parameters:
      - {$ref: '#/components/parameters/ItemId'}
    get:
      operationId: getItem
      responses:
        '200': {$ref: '#/components/responses/UserCreated'}
components:
  requestBodies:
    CreateUser:
      content:
        application/json:
          schema: {$ref: '#/components/schemas/CreateUser'}
  parameters:
    ItemId:
      name: itemId
      in: path
      required: true
      schema: {type: string, example: item-1}
  responses:
    UserCreated:
      description: Created
      content:
        application/json:
          schema: {$ref: '#/components/schemas/User'}
  schemas:
    BaseUser:
      type: object
      required: [username]
      properties:
        username: {type: string, example: alice}
    CreateUser:
      allOf:
        - {$ref: '#/components/schemas/BaseUser'}
        - type: object
          properties:
            profile:
              type: object
              properties:
                age: {type: integer, minimum: 18}
            roles:
              type: array
              items: {type: string, enum: [reader]}
    User:
      type: object
      properties: {id: {type: string}}
    Login:
      type: object
      properties:
        username: {type: string}
        password: {type: string}
    Upload:
      type: object
      properties:
        description: {type: string}
        attachment: {type: string, format: binary}
""")

    artifacts = generate_from_openapi()
    cases = {}
    datasets = {}
    for artifact in artifacts:
        cases.update(load_yaml(artifact.case_path)["cases"])
        datasets.update(load_yaml(artifact.dataset_path)["datasets"])
    by_operation = {case["openapi"]["operation_id"]: (case_id, case) for case_id, case in cases.items()}

    create_id, create = by_operation["createUser"]
    create_data = datasets[f"{create_id}.positive"]
    assert create["request"]["headers"]["Content-Type"] == "application/json"
    assert create["request"]["json"] == {
        "username": "{{ username }}",
        "profile": "{{ profile }}",
        "roles": "{{ roles }}",
    }
    assert create_data["values"]["username"] == "alice"
    assert "profile" not in create_data["values"]
    assert create_data["values"]["roles"] == ["reader"]
    assert create_data["unresolved_fields"] == ["profile"]
    assert create_data["expected_status_code"] == 201
    assert set(create["openapi"]) == {"source_id", "operation_id", "method", "path"}

    login_id, login = by_operation["login"]
    assert "data" in login["request"] and "json" not in login["request"]
    assert datasets[f"{login_id}.positive"]["expected_status_code"] == 204
    assert set(datasets[f"{login_id}.positive"]["unresolved_fields"]) == {"password", "username"}

    upload_id, upload = by_operation["uploadFile"]
    assert set(upload["request"]["data"]) == {"description"}
    assert set(upload["request"]["files"]) == {"attachment"}
    assert upload["request"]["params"] == {
        "attachment": "{{ attachment }}",
        "tenant": "{{ tenant }}",
    }
    assert "Content-Type" not in upload["request"].get("headers", {})
    assert datasets[f"{upload_id}.positive"]["values"] == {"tenant": "demo"}
    assert set(datasets[f"{upload_id}.positive"]["unresolved_fields"]) == {"attachment", "description"}

    _, get_item = by_operation["getItem"]
    assert get_item["request"]["path_params"] == {"itemId": "{{ itemId }}"}
    assert roots["generated"].exists()
