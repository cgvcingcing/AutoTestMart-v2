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
from bdd_framework.openapi.index import build_operation_index
from bdd_framework.openapi.runtime import OpenApiRuntimeValidationError, validate_execution
from bdd_framework.runtime.http import ApiCaseRunner, ApiExecutionError, _build_session, _request_arguments


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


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
"""
    )
    identity = build_operation_index()[0].identity
    valid = _response("http://127.0.0.1:9/items/item-1", 200, b'{"id":"item-1"}')

    validate_execution(identity, valid)

    invalid = _response("http://127.0.0.1:9/items/item-1", 200, b'{"id":1}')
    with pytest.raises(OpenApiRuntimeValidationError, match="OpenAPI operation 校验失败"):
        validate_execution(identity, invalid)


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
    runner = ApiCaseRunner()
    monkeypatch.setattr(
        "bdd_framework.runtime.http.get_case",
        lambda case_id, workspace: {
            "openapi": {
                "source_id": "fixture-source",
                "operation_id": "getPing",
                "method": "GET",
                "path": "/ping",
            },
            "request": {"method": "GET", "url": "https://example.test/ping"},
        },
    )
    monkeypatch.setattr(
        "bdd_framework.runtime.http.get_dataset_for_case",
        lambda dataset_id, case, workspace: {},
    )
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


def test_click_cli_validates_external_workspace(workspace_factory):
    roots = workspace_factory()

    result = CliRunner().invoke(main, ["--config", str(roots["config"]), "validate"])

    assert result.exit_code == 0, result.output
    assert "workspace: valid" in result.output
    assert "openapi operations: 1" in result.output


@pytest.mark.parametrize("command", ["contract", "run", "scaffold"])
def test_cli_subcommand_help_does_not_require_workspace_config(command: str, monkeypatch):
    monkeypatch.delenv("AI_BDD_CONFIG", raising=False)

    result = CliRunner().invoke(main, [command, "--help"])

    assert result.exit_code == 0, result.output
    assert "--help" in result.output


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
