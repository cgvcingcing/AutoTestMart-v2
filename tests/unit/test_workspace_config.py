from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from bdd_framework.config.workspace import (
    WorkspaceConfigError,
    configure_workspace,
    ensure_within,
    load_workspace_config,
    preflight_workspace_config,
    validate_workspace_inputs,
)
from bdd_framework.config.models import WorkspaceConfigModel


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_explicit_external_config_resolves_isolated_roots(workspace_factory):
    roots = workspace_factory()
    config = load_workspace_config()

    assert config.config_path == roots["config"]
    assert config.generated_path("cases", "cases") == roots["generated"] / "cases"
    assert config.input_paths("bdd_design") == [roots["bdd_design"]]
    assert validate_workspace_inputs(config) == []
    assert configure_workspace() == roots["config"]


def test_workspace_root_derives_managed_sibling_roots_and_creates_outputs(tmp_path, monkeypatch):
    workspace = tmp_path / "single-root-workspace"
    input_root = workspace / "input"
    (input_root / "openapi").mkdir(parents=True)
    (input_root / "bdd-design").mkdir(parents=True)
    (input_root / "openapi" / "ping.yaml").write_text("openapi: 3.0.3\n", encoding="utf-8")
    config_path = workspace / "ai-bdd.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "version": "2.0",
                "workspace": {
                    "root": str(workspace),
                    "project_name": "临时项目",
                    "requirement_name": "临时需求",
                },
                "inputs": {"openapi": ["openapi"], "bdd_design": ["bdd-design"]},
                "environment": {
                    "name": "test",
                    "kind": "test",
                    "base_url": "https://example.test",
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("AI_BDD_CONFIG", str(config_path))

    config = load_workspace_config()

    assert config.workspace_root == workspace
    assert config.input_root == workspace / "input"
    assert config.generated_root == workspace / "generated"
    assert config.runtime_root == workspace / "runtime"
    assert config.report_root == workspace / "reports"
    assert config.generated_root.is_dir()
    assert config.runtime_root.is_dir()
    assert config.report_root.is_dir()


@pytest.mark.parametrize(
    "obsolete_field",
    ["input_root", "generated_root", "runtime_root", "report_root"],
)
def test_obsolete_workspace_root_fields_are_rejected(workspace_factory, obsolete_field):
    roots = workspace_factory()
    data = yaml.safe_load(roots["config"].read_text(encoding="utf-8"))
    data["workspace"][obsolete_field] = str(roots["workspace"] / obsolete_field)
    roots["config"].write_text(yaml.safe_dump(data), encoding="utf-8")

    with pytest.raises(WorkspaceConfigError, match=obsolete_field):
        load_workspace_config()


def test_missing_explicit_config_is_rejected(monkeypatch):
    monkeypatch.delenv("AI_BDD_CONFIG", raising=False)
    with pytest.raises(WorkspaceConfigError, match="未指定外置配置"):
        configure_workspace()


def test_config_inside_repository_is_rejected(monkeypatch):
    monkeypatch.delenv("AI_BDD_CONFIG", raising=False)
    repository_config = Path(__file__).resolve().parents[2] / "config" / "templates" / "ai-bdd-workspace.yaml"

    with pytest.raises(WorkspaceConfigError, match="外置配置必须位于仓库外"):
        configure_workspace(repository_config)


def test_direct_config_load_inside_repository_is_rejected(monkeypatch):
    repository_config = REPOSITORY_ROOT / "config" / "templates" / "ai-bdd-workspace.yaml"
    monkeypatch.setenv("AI_BDD_CONFIG", str(repository_config))

    with pytest.raises(WorkspaceConfigError, match="外置配置必须位于仓库外"):
        load_workspace_config()


def test_obsolete_fallback_behavior_is_rejected(workspace_factory):
    roots = workspace_factory()
    data = yaml.safe_load(roots["config"].read_text(encoding="utf-8"))
    data["behavior"]["allow_project_fallback"] = False
    roots["config"].write_text(yaml.safe_dump(data), encoding="utf-8")

    with pytest.raises(WorkspaceConfigError, match="behavior.allow_project_fallback"):
        load_workspace_config()


def test_workspace_v1_is_rejected_without_compatibility_migration(workspace_factory):
    roots = workspace_factory()
    data = yaml.safe_load(roots["config"].read_text(encoding="utf-8"))
    data["version"] = "1.0"
    roots["config"].write_text(yaml.safe_dump(data), encoding="utf-8")

    with pytest.raises(WorkspaceConfigError, match="version"):
        load_workspace_config()


def test_cleanup_guard_rejects_input_and_unrelated_paths(workspace_factory):
    workspace_factory()
    config = load_workspace_config()
    generated_file = config.generated_root / "cases" / "case.yaml"

    assert ensure_within(generated_file, config.allowed_cleanup_roots()) == generated_file.resolve()
    with pytest.raises(WorkspaceConfigError):
        ensure_within(config.input_root / "openapi" / "ping.openapi.yaml", config.allowed_cleanup_roots())
    with pytest.raises(WorkspaceConfigError):
        ensure_within(Path.home() / "unrelated.txt", config.allowed_cleanup_roots())


def test_configured_paths_cannot_escape_declared_roots(workspace_factory):
    roots = workspace_factory(inputs={"openapi": ["../outside-openapi"]}, outputs={"cases": "../outside-cases"})
    config = load_workspace_config(roots["config"])

    with pytest.raises(WorkspaceConfigError, match="路径不在允许范围内"):
        config.input_paths("openapi")
    with pytest.raises(WorkspaceConfigError, match="路径不在允许范围内"):
        config.generated_path("cases", "cases")


def test_workspace_root_must_stay_outside_repository(workspace_factory):
    roots = workspace_factory()
    data = yaml.safe_load(roots["config"].read_text(encoding="utf-8"))
    data["workspace"]["root"] = str(Path(__file__).resolve().parents[2] / "formal-workspace")
    roots["config"].write_text(yaml.safe_dump(data), encoding="utf-8")

    with pytest.raises(WorkspaceConfigError, match="正式工作区 input_root 必须位于仓库外"):
        load_workspace_config()


@pytest.mark.parametrize(
    "base_url",
    [
        "https://user:password@example.test/api",
        "https://example.test/api?token=secret",
        "https://example.test/api#fragment",
    ],
)
def test_base_url_rejects_embedded_credentials_and_dynamic_parameters(workspace_factory, base_url):
    roots = workspace_factory()
    data = yaml.safe_load(roots["config"].read_text(encoding="utf-8"))
    data["environment"]["base_url"] = base_url
    roots["config"].write_text(yaml.safe_dump(data), encoding="utf-8")

    with pytest.raises(WorkspaceConfigError, match="environment.base_url"):
        load_workspace_config()


def test_data_source_type_is_closed(workspace_factory):
    roots = workspace_factory()
    data = yaml.safe_load(roots["config"].read_text(encoding="utf-8"))
    data["data_sources"] = [{"name": "bad", "type": "database", "path": "data"}]
    roots["config"].write_text(yaml.safe_dump(data), encoding="utf-8")

    with pytest.raises(WorkspaceConfigError, match="data_sources.0.type"):
        load_workspace_config()


def test_committed_workspace_schema_matches_runtime_model():
    schema_path = REPOSITORY_ROOT / "config/schema/ai-bdd-workspace.schema.json"

    assert json.loads(schema_path.read_text(encoding="utf-8")) == WorkspaceConfigModel.model_json_schema()


def test_generated_data_input_must_exist_when_configured(workspace_factory):
    workspace_factory(
        inputs={
            "openapi": ["openapi"],
            "raw_requirements": ["requirements/raw"],
            "bdd_design": ["bdd-design"],
            "generated_data": ["generated-data"],
        }
    )
    config = load_workspace_config()

    errors = validate_workspace_inputs(config)
    assert any("受控造数输入不存在" in item for item in errors)

    (config.input_root / "generated-data").mkdir()
    assert not any("受控造数输入不存在" in item for item in validate_workspace_inputs(config))


@pytest.mark.parametrize(
    "template_name",
    ["ai-bdd-workspace.yaml", "ai-bdd-workspace-full.yaml"],
)
def test_committed_workspace_templates_match_runtime_model(template_name):
    template_path = REPOSITORY_ROOT / "config" / "templates" / template_name

    model = WorkspaceConfigModel.model_validate(yaml.safe_load(template_path.read_text(encoding="utf-8")))

    assert model.transport.tls.verify is False
    assert model.environment.kind == "test"
    assert model.transport.retry.allowed_methods == ["GET", "HEAD", "OPTIONS", "TRACE"]
    assert model.inputs.normalized_prd is None


def test_preflight_returns_all_missing_identity_fields_without_creating_outputs(workspace_factory):
    roots = workspace_factory()
    document = yaml.safe_load(roots["config"].read_text(encoding="utf-8"))
    document["workspace"].pop("project_name")
    document["workspace"].pop("requirement_name")
    document["environment"].pop("name")
    document["environment"].pop("kind")
    roots["config"].write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    for output in (roots["generated"], roots["runtime"], roots["reports"]):
        if output.exists():
            import shutil

            shutil.rmtree(output)

    result = preflight_workspace_config(roots["config"])

    assert result["valid"] is False
    combined = "\n".join(result["errors"])
    for field in ("workspace.project_name", "workspace.requirement_name", "environment.name", "environment.kind"):
        assert field in combined
    assert not roots["generated"].exists()
    assert not roots["runtime"].exists()
    assert not roots["reports"].exists()


def test_g0_blocks_valid_openapi_without_operations(workspace_factory):
    workspace_factory(
        openapi="""openapi: 3.0.3
info: {title: Empty API, version: 1.0.0}
paths: {}
"""
    )
    from bdd_framework.orchestration.service import initialize_orchestration

    state = initialize_orchestration(load_workspace_config(), reviewer="tester")

    assert state.gates["G0"].status.value == "blocked"
    assert "没有可执行 operation" in state.gates["G0"].summary


def test_preflight_reports_missing_environment_reference_without_value(workspace_factory, monkeypatch):
    roots = workspace_factory()
    document = yaml.safe_load(roots["config"].read_text(encoding="utf-8"))
    document["environment"]["headers"] = {"Authorization": "Bearer ${MISSING_TEST_TOKEN}"}
    roots["config"].write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    monkeypatch.delenv("MISSING_TEST_TOKEN", raising=False)

    result = preflight_workspace_config(roots["config"])

    assert result["valid"] is False
    assert any("MISSING_TEST_TOKEN" in error for error in result["errors"])


def test_preflight_returns_controlled_error_for_invalid_yaml(workspace_factory):
    roots = workspace_factory()
    roots["config"].write_text("workspace: [\n", encoding="utf-8")

    result = preflight_workspace_config(roots["config"])

    assert result["valid"] is False
    assert any("外置配置无法读取" in error for error in result["errors"])


def test_g0_blocks_openapi_authentication_without_environment_header(workspace_factory):
    workspace_factory(
        openapi="""openapi: 3.0.3
info: {title: Protected API, version: 1.0.0}
security: [{bearerAuth: []}]
paths:
  /protected:
    get:
      operationId: getProtected
      responses: {'200': {description: OK}}
components:
  securitySchemes:
    bearerAuth: {type: http, scheme: bearer}
"""
    )
    from bdd_framework.orchestration.service import initialize_orchestration

    state = initialize_orchestration(load_workspace_config(), reviewer="tester")

    assert state.gates["G0"].status.value == "blocked"
    assert "environment.headers" in state.gates["G0"].summary


def test_non_text_requirement_requires_current_numbered_normalization(workspace_factory):
    roots = workspace_factory()
    image = roots["requirements"] / "prototype.png"
    image.write_bytes(b"image-v1")
    config = load_workspace_config()

    assert any("尚未生成 normalized" in item for item in validate_workspace_inputs(config))

    normalized = roots["requirements"] / "normalized"
    normalized.mkdir()
    requirement = roots["requirements"] / "requirement.md"
    image_digest = __import__("hashlib").sha256(image.read_bytes()).hexdigest()
    requirement_digest = __import__("hashlib").sha256(requirement.read_bytes()).hexdigest()
    (normalized / "20260812-01.md").write_text(
        "---\nsources:\n"
        f"  - path: {image.resolve()}\n    sha256: {image_digest}\n"
        f"  - path: {requirement.resolve()}\n    sha256: {requirement_digest}\n"
        "---\n# 原型识别结果\n",
        encoding="utf-8",
    )

    assert validate_workspace_inputs(config) == []
    assert "20260812-01.md" in {path.name for path in config.requirement_evidence_files()}

    image.write_bytes(b"image-v2")
    assert any("规范化需求已过期" in item for item in validate_workspace_inputs(config))


def test_removed_requirement_material_invalidates_numbered_normalization(workspace_factory):
    roots = workspace_factory()
    image = roots["requirements"] / "prototype.png"
    image.write_bytes(b"image")
    normalized = roots["requirements"] / "normalized"
    normalized.mkdir()
    requirement = roots["requirements"] / "requirement.md"
    image_digest = __import__("hashlib").sha256(image.read_bytes()).hexdigest()
    requirement_digest = __import__("hashlib").sha256(requirement.read_bytes()).hexdigest()
    (normalized / "20260812-01.md").write_text(
        "---\nsources:\n"
        f"  - path: {image.resolve()}\n    sha256: {image_digest}\n"
        f"  - path: {requirement.resolve()}\n    sha256: {requirement_digest}\n"
        "---\n# 规范化结果\n",
        encoding="utf-8",
    )
    image.unlink()

    errors = validate_workspace_inputs(load_workspace_config())

    assert any("记录了已移除的材料" in item for item in errors)


def test_direct_non_text_requirement_file_finds_sibling_normalization(workspace_factory):
    roots = workspace_factory(inputs={
        "openapi": ["openapi"],
        "raw_requirements": ["requirements/raw/prototype.png"],
        "bdd_design": ["bdd-design"],
    })
    prototype = roots["requirements"] / "prototype.png"
    prototype.write_bytes(b"image")
    normalized = roots["requirements"] / "normalized"
    normalized.mkdir()
    digest = __import__("hashlib").sha256(prototype.read_bytes()).hexdigest()
    (normalized / "20260812-01.md").write_text(
        "---\nsources:\n"
        f"  - path: {prototype.resolve()}\n    sha256: {digest}\n"
        "---\n# 规范化结果\n",
        encoding="utf-8",
    )

    config = load_workspace_config()

    assert validate_workspace_inputs(config) == []
    assert "20260812-01.md" in {path.name for path in config.requirement_evidence_files()}


def test_numbered_normalization_is_not_reclassified_when_directory_is_also_configured(
    workspace_factory,
):
    roots = workspace_factory()
    document = yaml.safe_load(roots["config"].read_text(encoding="utf-8"))
    document["inputs"]["normalized_prd"] = ["requirements/raw/normalized"]
    roots["config"].write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    normalized = roots["requirements"] / "normalized"
    normalized.mkdir()
    requirement = roots["requirements"] / "requirement.md"
    digest = __import__("hashlib").sha256(requirement.read_bytes()).hexdigest()
    (normalized / "20260812-01.md").write_text(
        "---\nsources:\n"
        f"  - path: {requirement.resolve()}\n    sha256: {digest}\n"
        "---\n# 规范化结果\n",
        encoding="utf-8",
    )

    config = load_workspace_config()

    assert validate_workspace_inputs(config) == []
    assert [path.name for path in config.requirement_evidence_files()].count("20260812-01.md") == 1
