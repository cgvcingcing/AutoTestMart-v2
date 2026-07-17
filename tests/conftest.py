from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import pytest
import yaml

from bdd_framework.config.workspace import configure_workspace


PING_OPENAPI = """openapi: 3.0.3
info:
  title: Temporary test API
  version: 1.0.0
paths:
  /ping:
    get:
      operationId: getPing
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema:
                type: object
                required: [status]
                properties:
                  status:
                    type: string
"""


@pytest.fixture
def workspace_factory(tmp_path: Path, monkeypatch) -> Callable[..., dict[str, Path]]:
    """Create a fully external, per-test workspace without repository fixtures."""

    def create(
        *,
        openapi: str = PING_OPENAPI,
        inputs: dict[str, Any] | None = None,
        outputs: dict[str, str] | None = None,
        environment: dict[str, Any] | None = None,
        behavior: dict[str, Any] | None = None,
        openapi_compatibility: dict[str, Any] | None = None,
    ) -> dict[str, Path]:
        workspace = tmp_path / "external-workspace"
        roots = {
            "workspace": workspace,
            "inputs": workspace / "inputs",
            "generated": workspace / "generated",
            "runtime": workspace / "runtime",
            "reports": workspace / "reports",
        }
        openapi_dir = roots["inputs"] / "openapi"
        design_dir = roots["inputs"] / "bdd-design"
        openapi_dir.mkdir(parents=True, exist_ok=True)
        design_dir.mkdir(parents=True, exist_ok=True)
        (openapi_dir / "ping.openapi.yaml").write_text(openapi, encoding="utf-8")

        config_path = workspace / "config" / "ai-bdd.yaml"
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            yaml.safe_dump(
                {
                    "version": "2.0",
                    "workspace": {
                        "input_root": str(roots["inputs"]),
                        "generated_root": str(roots["generated"]),
                        "runtime_root": str(roots["runtime"]),
                        "report_root": str(roots["reports"]),
                    },
                    "inputs": inputs or {"openapi": ["openapi"], "bdd_design": ["bdd-design"]},
                    "outputs": outputs
                    or {
                        "clarification": "clarification",
                        "normalized_prd": "normalized-prd",
                        "bdd_design_scaffold": "bdd-design-scaffold",
                        "bindings": "bindings",
                        "executable_features": "executable-features",
                        "cases": "cases",
                        "datasets": "datasets",
                        "quality_reports": "quality-coverage",
                        "allure_results": "allure-results",
                        "allure_report": "allure-report",
                    },
                    "environment": environment or {"base_url": "http://127.0.0.1:9", "headers": {}},
                    "behavior": behavior
                    or {"clean_before_run": True, "fail_on_unresolved_binding": True},
                    **(
                        {"openapi_compatibility": openapi_compatibility}
                        if openapi_compatibility is not None
                        else {}
                    ),
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        monkeypatch.setenv("AI_BDD_CONFIG", str(config_path))
        configure_workspace(config_path)
        roots["config"] = config_path
        roots["openapi"] = openapi_dir
        roots["bdd_design"] = design_dir
        return roots

    return create
