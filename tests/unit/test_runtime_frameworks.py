from __future__ import annotations

import re
from pathlib import Path

from click.testing import CliRunner
import pytest
import requests

from bdd_framework.ai_pipeline import generate_bdd
from bdd_framework.behave_support import install_behave_support
from bdd_framework.cli import main
from bdd_framework.openapi_index import build_operation_index
from bdd_framework.openapi_runtime import OpenApiRuntimeValidationError, validate_execution
from bdd_framework.redaction import REDACTED, redact_data
from bdd_framework.request_runner import _build_session, _request_arguments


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

    environment_path, steps_path = install_behave_support(feature_dir)

    assert environment_path == feature_dir / "environment.py"
    assert steps_path == feature_dir / "steps" / "api_steps.py"
    assert "def before_all" in environment_path.read_text(encoding="utf-8")
    assert "@when" in steps_path.read_text(encoding="utf-8")
    database_steps = feature_dir / "steps" / "database_steps.py"
    assert database_steps.exists()
    assert "数据库命名查询" in database_steps.read_text(encoding="utf-8")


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


def test_redaction_masks_urls_embedded_in_exception_text():
    redacted = redact_data(
        RuntimeError("upstream failed at https://example.test/callback?token=secret&visible=yes; retry")
    )

    assert "secret" not in redacted
    assert f"token={REDACTED}" in redacted
    assert "visible=yes" in redacted


def _response(url: str, status: int, body: bytes) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response.headers["Content-Type"] = "application/json"
    response._content = body
    response.request = requests.Request("GET", url).prepare()
    return response
