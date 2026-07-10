from __future__ import annotations

from pathlib import Path

import pytest
from openapi_spec_validator.validation.exceptions import OpenAPIValidationError

from bdd_framework.openapi_generator import generate_from_openapi
from bdd_framework.openapi_index import load_openapi_documents
from bdd_framework.workspace_config import configure_workspace, load_workspace_config
from bdd_framework.yaml_utils import load_yaml
from scripts.run_schemathesis_contract import build_command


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


def test_generated_case_contains_metadata_but_no_implicit_assertions(monkeypatch):
    configure_workspace(project_fixtures=True)
    config = load_workspace_config()
    artifacts = generate_from_openapi()
    case = load_yaml(artifacts[0].case_path)["cases"][artifacts[0].case_id]

    assert artifacts[0].feature_path is None
    assert "assert" not in case
    assert "schema_assert" not in case
    assert case["openapi"]["response_schema"]["type"] == "object"

    for artifact in artifacts:
        artifact.case_path.unlink(missing_ok=True)
        artifact.dataset_path.unlink(missing_ok=True)
    if config.generated_root.exists():
        import shutil

        shutil.rmtree(config.generated_root)


def test_schemathesis_4_command_uses_url_and_machine_readable_report(tmp_path):
    command = build_command(
        Path("/venv/bin/schemathesis"),
        tmp_path / "api.yaml",
        "http://example.test",
        "all",
        tmp_path / "result.ndjson",
    )

    assert "--url" in command
    assert "--base-url" not in command
    assert command[command.index("--report") + 1] == "ndjson"
    assert "--report-ndjson-path" in command
