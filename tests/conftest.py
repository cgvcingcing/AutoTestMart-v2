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
            "inputs": workspace / "input",
            "generated": workspace / "generated",
            "runtime": workspace / "runtime",
            "reports": workspace / "reports",
        }
        openapi_dir = roots["inputs"] / "openapi"
        design_dir = roots["inputs"] / "bdd-design"
        requirement_dir = roots["inputs"] / "requirements" / "raw"
        openapi_dir.mkdir(parents=True, exist_ok=True)
        design_dir.mkdir(parents=True, exist_ok=True)
        requirement_dir.mkdir(parents=True, exist_ok=True)
        (openapi_dir / "ping.openapi.yaml").write_text(openapi, encoding="utf-8")
        (requirement_dir / "requirement.md").write_text(
            "# 服务状态\n\n服务启动后，查询接口应返回正常状态。\n",
            encoding="utf-8",
        )

        config_path = workspace / "config" / "ai-bdd.yaml"
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            yaml.safe_dump(
                {
                    "version": "2.0",
                    "workspace": {
                        "root": str(workspace),
                        "project_name": "临时测试项目",
                        "requirement_name": "服务状态",
                    },
                    "inputs": inputs
                    or {
                        "openapi": ["openapi"],
                        "raw_requirements": ["requirements/raw"],
                        "bdd_design": ["bdd-design"],
                    },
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
                    "environment": environment
                    or {
                        "name": "test",
                        "kind": "test",
                        "base_url": "http://127.0.0.1:9",
                        "headers": {},
                    },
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
        roots["requirements"] = requirement_dir
        return roots

    return create
