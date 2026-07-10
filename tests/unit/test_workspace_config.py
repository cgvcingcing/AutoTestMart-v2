from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from bdd_framework.workspace_config import (
    WorkspaceConfigError,
    configure_workspace,
    ensure_within,
    load_workspace_config,
    validate_workspace_inputs,
)


def test_project_fixture_config_resolves_external_roots(monkeypatch):
    monkeypatch.delenv("AI_BDD_CONFIG", raising=False)
    path = configure_workspace(project_fixtures=True)
    config = load_workspace_config()

    assert path == config.config_path
    assert config.input_root.name == "inputs"
    assert config.generated_path("cases", "cases") == config.generated_root / "cases"
    assert validate_workspace_inputs(config) == []
    assert configure_workspace() == path


def test_missing_explicit_config_is_rejected(monkeypatch):
    monkeypatch.delenv("AI_BDD_CONFIG", raising=False)
    with pytest.raises(WorkspaceConfigError, match="未指定外置配置"):
        configure_workspace()


def test_formal_config_inside_repository_is_rejected(monkeypatch):
    monkeypatch.delenv("AI_BDD_CONFIG", raising=False)
    repository_config = Path(__file__).resolve().parents[2] / "config" / "examples" / "ai-bdd-workspace.example.yaml"

    with pytest.raises(WorkspaceConfigError, match="正式配置必须位于仓库外"):
        configure_workspace(repository_config)


def test_config_schema_rejects_project_fallback(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    input_root = workspace / "inputs"
    (input_root / "openapi").mkdir(parents=True)
    config_path = workspace / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "version": "1.0",
                "workspace": {
                    "input_root": str(input_root),
                    "generated_root": str(workspace / "generated"),
                    "runtime_root": str(workspace / "runtime"),
                    "report_root": str(workspace / "reports"),
                },
                "inputs": {"openapi": ["openapi"]},
                "environment": {"base_url": "http://example.test"},
                "behavior": {"allow_project_fallback": True},
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("AI_BDD_CONFIG", str(config_path))

    with pytest.raises(WorkspaceConfigError, match="False was expected"):
        load_workspace_config()


def test_cleanup_guard_rejects_input_and_unrelated_paths(monkeypatch):
    configure_workspace(project_fixtures=True)
    config = load_workspace_config()
    generated_file = config.generated_root / "cases" / "case.yaml"

    assert ensure_within(generated_file, config.allowed_cleanup_roots()) == generated_file.resolve()
    with pytest.raises(WorkspaceConfigError):
        ensure_within(config.input_root / "openapi" / "ping.openapi.yaml", config.allowed_cleanup_roots())
    with pytest.raises(WorkspaceConfigError):
        ensure_within(Path.home() / "unrelated.txt", config.allowed_cleanup_roots())


def test_configured_input_and_output_paths_cannot_escape_declared_roots(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    input_root = workspace / "inputs"
    (input_root / "openapi").mkdir(parents=True)
    config_path = workspace / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "version": "1.0",
                "workspace": {
                    "input_root": str(input_root),
                    "generated_root": str(workspace / "generated"),
                    "runtime_root": str(workspace / "runtime"),
                    "report_root": str(workspace / "reports"),
                },
                "inputs": {"openapi": ["../outside-openapi"]},
                "outputs": {"cases": "../outside-cases"},
                "environment": {"base_url": "http://example.test"},
                "behavior": {"allow_project_fallback": False},
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("AI_BDD_CONFIG", str(config_path))
    config = load_workspace_config()

    with pytest.raises(WorkspaceConfigError, match="路径不在允许范围内"):
        config.input_paths("openapi")
    with pytest.raises(WorkspaceConfigError, match="路径不在允许范围内"):
        config.generated_path("cases", "cases")


def test_workspace_roots_must_not_overlap(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    input_root = workspace / "shared"
    (input_root / "openapi").mkdir(parents=True)
    config_path = workspace / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "version": "1.0",
                "workspace": {
                    "input_root": str(input_root),
                    "generated_root": str(input_root / "generated"),
                    "runtime_root": str(workspace / "runtime"),
                    "report_root": str(workspace / "reports"),
                },
                "inputs": {"openapi": ["openapi"]},
                "environment": {"base_url": "http://example.test"},
                "behavior": {"allow_project_fallback": False},
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("AI_BDD_CONFIG", str(config_path))

    with pytest.raises(WorkspaceConfigError, match="workspace roots 必须彻底隔离"):
        load_workspace_config()


def test_formal_workspace_roots_must_stay_outside_repository(tmp_path, monkeypatch):
    project_root = Path(__file__).resolve().parents[2]
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "version": "1.0",
                "workspace": {
                    "input_root": str(project_root / "formal-inputs"),
                    "generated_root": str(tmp_path / "generated"),
                    "runtime_root": str(tmp_path / "runtime"),
                    "report_root": str(tmp_path / "reports"),
                },
                "inputs": {"openapi": ["openapi"]},
                "environment": {"base_url": "http://example.test"},
                "behavior": {"allow_project_fallback": False},
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    monkeypatch.delenv("AI_BDD_PROJECT_FIXTURES", raising=False)
    monkeypatch.setenv("AI_BDD_CONFIG", str(config_path))

    with pytest.raises(WorkspaceConfigError, match="正式工作区 input_root 必须位于仓库外"):
        load_workspace_config()
