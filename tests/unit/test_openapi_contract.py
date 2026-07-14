from __future__ import annotations

from pathlib import Path

import pytest
from openapi_spec_validator.validation.exceptions import OpenAPIValidationError

from bdd_framework.openapi_generator import generate_from_openapi
from bdd_framework.openapi_index import load_openapi_documents, resolve_schema
from bdd_framework.workspace_config import configure_workspace, load_workspace_config
from bdd_framework.yaml_utils import load_yaml
from bdd_framework.contract_runner import build_command, printable_command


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


def test_recursive_schema_resolution_stops_at_reference_boundary():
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

    resolved = resolve_schema({"$ref": "#/components/schemas/Node"}, spec)

    assert resolved["properties"]["name"] == {"type": "string"}
    assert resolved["properties"]["children"]["items"] == {
        "$ref": "#/components/schemas/Node"
    }


def test_generated_case_contains_metadata_but_no_implicit_assertions(workspace_factory):
    workspace_factory()
    configure_workspace()
    config = load_workspace_config()
    artifacts = generate_from_openapi()
    case = load_yaml(artifacts[0].case_path)["cases"][artifacts[0].case_id]

    assert artifacts[0].feature_path is None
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
        "http://example.test",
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
    assert "Authorization:***REDACTED***" in printable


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
    assert datasets[f"{upload_id}.positive"]["values"] == {}
    assert set(datasets[f"{upload_id}.positive"]["unresolved_fields"]) == {"attachment", "description"}

    _, get_item = by_operation["getItem"]
    assert get_item["request"]["path_params"] == {"itemId": "{{ itemId }}"}
    assert roots["generated"].exists()
