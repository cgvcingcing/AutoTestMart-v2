from __future__ import annotations

import re
from pathlib import Path
import subprocess
import sys

from click.testing import CliRunner
import pytest
import requests

from bdd_framework.ai.artifacts import generate_bdd
from bdd_framework.behave_support import install_behave_support
from bdd_framework.cli import main
from bdd_framework.config.workspace import load_workspace_config
from bdd_framework.openapi.index import build_operation_index
from bdd_framework.openapi.runtime import (
    OpenApiRuntimeValidationError,
    OpenApiRuntimeValidator,
    validate_execution,
)
from bdd_framework.runtime.cases import RuntimeAssetSnapshot
from bdd_framework.runtime.http import (
    ApiCaseRunner,
    ApiExecutionError,
    _build_session,
    _prepare_file_value,
    _prepare_request_config,
    _request_arguments,
)


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_multipart_request_lets_requests_generate_content_type_boundary():
    prepared = _prepare_request_config(
        {
            "method": "POST",
            "url": "https://example.test/upload",
            "headers": {"Content-Type": "multipart/form-data", "X-Tenant": "demo"},
            "files": {"file": ("fixture.xlsx", b"PK")},
        },
        {"headers": {"Authorization": "Bearer secret"}},
        {},
    )

    assert prepared["headers"] == {"Authorization": "Bearer secret", "X-Tenant": "demo"}
    assert prepared["files"] == {"file": ("fixture.xlsx", b"PK")}


def test_openapi_core_validates_request_and_response_for_exact_operation(workspace_factory):
    workspace_factory(
        openapi="""openapi: 3.0.3
info: {title: Runtime, version: 1.0.0}
paths:
  /items/{itemId}:
    get:
      operationId: getItem
      parameters:
        - in: path
          name: itemId
          required: true
          schema: {type: string}
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema:
                type: object
                required: [id]
                properties:
                  id: {type: string}
""",
    )
    identity = build_operation_index()[0].identity
    valid = _response("http://127.0.0.1:9/items/item-1", 200, b'{"id":"item-1"}')

    validate_execution(identity, valid)

    invalid = _response("http://127.0.0.1:9/items/item-1", 200, b'{"id":1}')
    with pytest.raises(OpenApiRuntimeValidationError, match="OpenAPI operation 校验失败"):
        validate_execution(identity, invalid)


def test_run_scoped_openapi_validator_builds_source_once(workspace_factory, monkeypatch):
    workspace_factory()
    identity = build_operation_index()[0].identity
    valid = _response("http://127.0.0.1:9/ping", 200, b'{"status":"ok"}')
    original = __import__(
        "bdd_framework.openapi.runtime",
        fromlist=["OpenAPI"],
    ).OpenAPI.from_dict
    calls = []

    def tracked_from_dict(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(
        "bdd_framework.openapi.runtime.OpenAPI.from_dict",
        tracked_from_dict,
    )
    validator = OpenApiRuntimeValidator()

    validate_execution(identity, valid, validator=validator)
    validate_execution(identity, valid, validator=validator)

    assert calls == [True]


def test_runtime_validation_normalizes_java_generator_placeholder_schemas(workspace_factory):
    workspace_factory(
        openapi="""openapi: 3.0.3
info: {title: Runtime placeholders, version: 1.0.0}
paths:
  /calculate:
    post:
      operationId: calculate
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              properties:
                evaluateTime: {$ref: '#/components/schemas/Instant'}
                payload:
                  type: object
                  additionalProperties: {$ref: '#/components/schemas/Object'}
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema:
                type: object
                properties:
                  code: {type: string}
                  data: {$ref: '#/components/schemas/T'}
components:
  schemas:
    Instant:
      type: object
      externalDocs: {description: external package, url: java.time}
    Object:
      type: object
      externalDocs: {description: external package, url: java.lang}
    T:
      type: object
      externalDocs: {description: external package, url: ''}
""",
        openapi_compatibility={
            "spring_generated": "disabled",
            "java_generator_placeholders": True,
            "nullable_properties": [],
        },
    )
    identity = build_operation_index()[0].identity
    response = requests.Response()
    response.status_code = 200
    response.headers["Content-Type"] = "application/json"
    response._content = b'{"code":"SUCCESS","data":null}'
    response.request = requests.Request(
        "POST",
        "http://127.0.0.1:9/calculate",
        json={
            "evaluateTime": "2030-01-01T11:00:00Z",
            "payload": {"items": [{"itemCode": "SKU-001"}]},
        },
    ).prepare()

    validate_execution(identity, response)


def test_requests_transport_uses_retry_pool_proxy_timeout_and_tls_policy():
    session = _build_session(
        {
            "pool_connections": 7,
            "pool_maxsize": 13,
            "trust_env": False,
            "proxy": "http://proxy.example:8080",
            "retry": {
                "total": 4,
                "backoff_factor": 0.25,
                "statuses": [429, 503],
                "allowed_methods": ["GET", "POST"],
            },
        }
    )
    adapter = session.get_adapter("https://example.test")

    assert session.trust_env is False
    assert session.proxies == {
        "http": "http://proxy.example:8080",
        "https": "http://proxy.example:8080",
    }
    assert adapter._pool_connections == 7
    assert adapter._pool_maxsize == 13
    assert adapter.max_retries.total == 4
    assert adapter.max_retries.backoff_factor == 0.25
    assert adapter.max_retries.status_forcelist == (429, 503)
    assert adapter.max_retries.allowed_methods == frozenset({"GET", "POST"})

    default_arguments = _request_arguments(
        {"method": "get", "url": "https://self-signed.example.test"},
        {},
    )
    assert default_arguments["verify"] is False

    arguments = _request_arguments(
        {"method": "post", "url": "https://example.test/items", "json": {"id": "1"}},
        {
            "connect_timeout_seconds": 2,
            "read_timeout_seconds": 9,
            "tls": {
                "verify": True,
                "ca_bundle": "/external/ca.pem",
                "client_cert": "/external/client.pem",
                "client_key": "/external/client.key",
            },
        },
    )
    assert arguments["method"] == "POST"
    assert arguments["timeout"] == (2.0, 9.0)
    assert arguments["verify"] == "/external/ca.pem"
    assert arguments["cert"] == ("/external/client.pem", "/external/client.key")


def test_prepare_file_value_reads_explicit_absolute_path(tmp_path):
    fixture = tmp_path / "fixture.xlsx"
    fixture.write_bytes(b"xlsx-content")

    prepared = _prepare_file_value(
        {
            "path": str(fixture),
            "filename": "products.xlsx",
            "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        },
        allowed_roots=(tmp_path,),
    )

    assert prepared == (
        "products.xlsx",
        b"xlsx-content",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def test_prepare_file_value_rejects_relative_or_missing_path(tmp_path):
    with pytest.raises(ValueError, match="must be absolute"):
        _prepare_file_value({"path": "fixture.xlsx"}, allowed_roots=(tmp_path,))

    with pytest.raises(ValueError, match="does not exist"):
        _prepare_file_value({"path": str(tmp_path / "missing.xlsx")}, allowed_roots=(tmp_path,))


def test_prepare_file_value_rejects_workspace_escape_and_symlink(tmp_path):
    allowed = tmp_path / "input"
    allowed.mkdir()
    outside = tmp_path / "private.txt"
    outside.write_text("secret", encoding="utf-8")

    with pytest.raises(ValueError, match="允许范围"):
        _prepare_file_value({"path": str(outside)}, allowed_roots=(allowed,))

    link = allowed / "linked.txt"
    link.symlink_to(outside)
    with pytest.raises(ValueError, match="允许范围"):
        _prepare_file_value({"path": str(link)}, allowed_roots=(allowed,))


def test_api_case_runner_closes_owned_session_but_not_borrowed_session(workspace_factory, monkeypatch):
    workspace_factory()
    owned = ApiCaseRunner()
    owned_closed = []
    monkeypatch.setattr(owned.session, "close", lambda: owned_closed.append(True))

    owned.close()
    owned.close()

    assert owned_closed == [True]

    external = requests.Session()
    external_closed = []
    monkeypatch.setattr(external, "close", lambda: external_closed.append(True))
    borrowed = ApiCaseRunner(session=external, workspace=owned.workspace)
    borrowed.close()

    assert external_closed == []


def test_api_case_runner_redacts_transport_error_and_suppresses_sensitive_cause(
    workspace_factory,
    monkeypatch,
):
    workspace_factory()
    runner = ApiCaseRunner(assets=RuntimeAssetSnapshot(
        cases={"api.ping": {
            "id": "api.ping",
            "openapi": {
                "source_id": "fixture-source",
                "operation_id": "getPing",
                "method": "GET",
                "path": "/ping",
            },
            "request": {"method": "GET", "url": "https://example.test/ping"},
        }},
        datasets={},
        external_data={},
    ))
    monkeypatch.setattr(
        runner.session,
        "request",
        lambda **kwargs: (_ for _ in ()).throw(
            requests.ConnectionError(
                "failed https://api-user:api-password@example.test?token=secret"
            )
        ),
    )

    with pytest.raises(ApiExecutionError) as raised:
        runner.run("api.ping", None, 1)

    message = str(raised.value)
    assert "api-user" not in message
    assert "api-password" not in message
    assert "secret" not in message
    assert raised.value.__cause__ is None
    runner.close()


def test_api_case_runner_renders_runtime_templates_inside_dataset_values(
    workspace_factory,
    monkeypatch,
):
    workspace_factory()
    operation = {
        "source_id": "fixture-source",
        "operation_id": "calculate",
        "method": "POST",
        "path": "/calculate",
    }
    runner = ApiCaseRunner(
        runtime_params={"runEpochSeconds": 1783900800},
        assets=RuntimeAssetSnapshot(
            cases={
                "api.calculate": {
                    "id": "api.calculate",
                    "openapi": {**operation},
                    "request": {
                        "method": "POST",
                        "url": "https://example.test/calculate",
                        "json": {"evaluateTime": "{{ evaluateTime }}"},
                    },
                },
            },
            datasets={
                "api.calculate.positive": {
                    "case_id": "api.calculate",
                    "operation": operation,
                    "values": {
                        "evaluateTime": "{{ (runEpochSeconds + 900) | utc_iso8601 }}",
                    },
                },
            },
            external_data={},
        ),
    )
    captured = {}

    def request(**kwargs):
        captured.update(kwargs)
        response = requests.Response()
        response.status_code = 200
        response.headers["Content-Type"] = "application/json"
        response._content = b'{"code":"SUCCESS"}'
        response.request = requests.Request("POST", kwargs["url"], json=kwargs["json"]).prepare()
        return response

    monkeypatch.setattr(runner.session, "request", request)

    runner.run("api.calculate", "api.calculate.positive", 1)

    assert captured["json"] == {"evaluateTime": "2026-07-13T00:15:00Z"}
    runner.close()


def test_api_case_runner_loads_runtime_assets_once(workspace_factory, monkeypatch):
    workspace_factory()
    operation = {
        "source_id": "fixture-source",
        "operation_id": "getPing",
        "method": "GET",
        "path": "/ping",
    }
    snapshot = RuntimeAssetSnapshot(
        cases={
            "api.ping": {
                "id": "api.ping",
                "openapi": operation,
                "request": {"method": "GET", "url": "https://example.test/ping"},
            }
        },
        datasets={},
        external_data={},
    )
    loads = []
    monkeypatch.setattr(
        RuntimeAssetSnapshot,
        "load",
        classmethod(lambda cls, workspace: loads.append(workspace) or snapshot),
    )
    runner = ApiCaseRunner()

    def request(**kwargs):
        response = requests.Response()
        response.status_code = 200
        response.headers["Content-Type"] = "application/json"
        response._content = b'{"status":"ok"}'
        response.request = requests.Request("GET", kwargs["url"]).prepare()
        return response

    monkeypatch.setattr(runner.session, "request", request)

    runner.run("api.ping", None, 1)
    runner.run("api.ping", None, 2)

    assert loads == [runner.workspace]
    runner.close()


def test_dynamic_sql_external_data_is_reloaded_per_operation(workspace_factory, monkeypatch):
    workspace_factory()
    workspace = load_workspace_config()
    operation = {
        "source_id": "fixture-source",
        "operation_id": "getPing",
        "method": "GET",
        "path": "/ping",
    }
    case = {"id": "api.ping", "openapi": operation}
    dataset = {"case_id": "api.ping", "operation": operation, "values": {}}
    loads = []

    def dynamic_data(_workspace):
        loads.append(True)
        return {"datasets": {"api.ping.dynamic": {"value": len(loads)}}}

    monkeypatch.setattr("bdd_framework.runtime.cases.load_external_data", dynamic_data)
    snapshot = RuntimeAssetSnapshot(
        cases={"api.ping": case},
        datasets={"api.ping.dynamic": dataset},
        external_data={},
        workspace=workspace,
        dynamic_external_data=True,
    )

    first = snapshot.dataset_for_case("api.ping.dynamic", case)
    second = snapshot.dataset_for_case("api.ping.dynamic", case)

    assert first == {"value": 1}
    assert second == {"value": 2}
    assert loads == [True, True]


def test_click_cli_validates_external_workspace(workspace_factory):
    roots = workspace_factory()

    result = CliRunner().invoke(main, ["--config", str(roots["config"]), "validate"])

    assert result.exit_code == 0, result.output
    assert "workspace: valid" in result.output
    assert "openapi operations: 1" in result.output


@pytest.mark.parametrize("command", ["scaffold", "binding", "ai"])
def test_cli_subcommand_help_does_not_require_workspace_config(command: str, monkeypatch):
    monkeypatch.delenv("AI_BDD_CONFIG", raising=False)

    result = CliRunner().invoke(main, [command, "--help"])

    assert result.exit_code == 0, result.output
    assert "--help" in result.output


def test_cli_does_not_expose_ungated_execution_commands():
    result = CliRunner().invoke(main, ["--help"])

    assert result.exit_code == 0
    commands = {line.strip().split()[0] for line in result.output.splitlines() if line.startswith("  ")}
    assert {"run", "pipeline", "contract"}.isdisjoint(commands)


def test_packaged_behave_support_installs_into_external_feature_directory(tmp_path: Path):
    feature_dir = tmp_path / "external-workspace" / "generated" / "executable-features"

    installed = install_behave_support(feature_dir)

    assert installed.environment == feature_dir / "environment.py"
    assert installed.api_steps == feature_dir / "steps" / "api_steps.py"
    assert installed.database_steps == feature_dir / "steps" / "database_steps.py"
    assert "def before_all" in installed.environment.read_text(encoding="utf-8")
    api_steps_text = installed.api_steps.read_text(encoding="utf-8")
    assert "@when" in api_steps_text
    assert '@when(\'执行接口用例 "{case_id}"\')' not in api_steps_text
    assert "响应体应符合 OpenAPI schema" not in api_steps_text
    assert installed.database_steps.exists()
    assert "数据库命名查询" in installed.database_steps.read_text(encoding="utf-8")

    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import runpy; "
                f"runpy.run_path({str(installed.environment)!r}); "
                f"runpy.run_path({str(installed.api_steps)!r}); "
                f"runpy.run_path({str(installed.database_steps)!r})"
            ),
        ],
        cwd=REPOSITORY_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_template_provider_generates_content_derived_unique_draft_ids(workspace_factory, tmp_path):
    workspace_factory()
    first_prd = tmp_path / "first.md"
    second_prd = tmp_path / "second.md"
    first_prd.write_text("用户查询商品。", encoding="utf-8")
    second_prd.write_text("用户删除商品。", encoding="utf-8")
    first = generate_bdd(first_prd, tmp_path / "first.feature").read_text(encoding="utf-8")
    second = generate_bdd(second_prd, tmp_path / "second.feature").read_text(encoding="utf-8")
    pattern = re.compile(r"draft_id: (bdd-[0-9a-f]{16})")

    assert pattern.search(first)
    assert pattern.search(second)
    assert pattern.search(first).group(1) != pattern.search(second).group(1)
    assert "provider: template" in first
    assert "scaffold: true" in first


def _response(url: str, status: int, body: bytes) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response.headers["Content-Type"] = "application/json"
    response._content = body
    response.request = requests.Request("GET", url).prepare()
    return response
