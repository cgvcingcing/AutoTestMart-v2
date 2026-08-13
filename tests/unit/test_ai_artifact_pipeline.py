from __future__ import annotations

from pathlib import Path
import re

import pytest
import yaml

from bdd_framework.application.cleanup import clean_generated_artifacts
from bdd_framework.application.design_artifacts import _validated_raw_path, generate_design_artifacts
from bdd_framework.infrastructure.manifest import load_manifest, record_generated
from bdd_framework.config.workspace import WorkspaceConfigError, configure_workspace, load_workspace_config


def _write_workspace_config(tmp_path: Path) -> tuple[Path, Path, Path]:
    input_root = tmp_path / "input"
    raw_root = input_root / "raw-requirements"
    openapi_root = input_root / "openapi"
    raw_root.mkdir(parents=True)
    openapi_root.mkdir(parents=True)
    (openapi_root / "ping.openapi.yaml").write_text(
        """openapi: 3.0.3
info:
  title: Fixture
  version: 1.0.0
paths: {}
""",
        encoding="utf-8",
    )
    config_path = tmp_path / "config" / "ai-bdd.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        yaml.safe_dump(
            {
                "version": "2.0",
                "workspace": {
                    "root": str(tmp_path),
                    "project_name": "临时项目",
                    "requirement_name": "临时需求",
                },
                "inputs": {
                    "openapi": ["openapi"],
                    "raw_requirements": ["raw-requirements"],
                    "normalized_prd": ["normalized-prd-input"],
                    "bdd_design": ["bdd-design"],
                },
                "outputs": {
                    "clarification": "clarification",
                    "normalized_prd": "normalized-prd",
                    "bdd_design_scaffold": "bdd-design-scaffold",
                },
                "environment": {
                    "name": "test",
                    "kind": "test",
                    "base_url": "http://example.test",
                    "headers": {},
                },
                "behavior": {"clean_before_run": True},
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    return config_path, input_root, raw_root


def test_pipeline_reads_only_external_text_and_generates_design_bdd(tmp_path):
    config_path, _, raw_root = _write_workspace_config(tmp_path)
    (raw_root / "search.md").write_text("用户可以搜索商品。", encoding="utf-8")
    (raw_root / "screenshot.png").write_bytes(b"not-an-image")
    configure_workspace(config_path)
    generate_design_artifacts()

    generated_root = tmp_path / "generated"
    assert (generated_root / "clarification" / "search.md").exists()
    assert (generated_root / "normalized-prd" / "search.md").exists()
    feature_path = generated_root / "bdd-design-scaffold" / "search.feature"
    feature = feature_path.read_text(encoding="utf-8")
    assert re.search(r"@SCN-DRAFT-[0-9A-F]{10}\b", feature)
    assert re.search(r"draft_id: bdd-[0-9a-f]{16}\b", feature)
    assert re.search(r"source_hash: [0-9a-f]{64}\b", feature)
    assert "provider: template" in feature
    assert "scaffold: true" in feature
    assert "@template-scaffold" in feature
    assert "@unresolved" in feature
    assert "执行接口用例" not in feature
    assert "case_id" not in feature
    assert "JSONPath" not in feature
    assert not (generated_root / "bdd-design-scaffold" / "screenshot.feature").exists()

    manifest = load_manifest()["artifacts"]
    manifest_paths = {Path(item["path"]) for item in manifest}
    assert manifest_paths == {
        (generated_root / "clarification" / "search.md").resolve(),
        (generated_root / "normalized-prd" / "search.md").resolve(),
        feature_path.resolve(),
    }
    assert all(item["cleanup"] is False for item in manifest)

    removable = generated_root / "cases" / "temporary.yaml"
    removable.parent.mkdir(parents=True)
    removable.write_text("cases: {}\n", encoding="utf-8")
    record_generated([removable], "temporary_execution_artifact")
    clean_generated_artifacts()

    assert feature_path.exists()
    assert (generated_root / "clarification" / "search.md").exists()
    assert (generated_root / "normalized-prd" / "search.md").exists()
    assert not removable.exists()
    retained_manifest = load_manifest()["artifacts"]
    assert len(retained_manifest) == 3
    assert all(item["cleanup"] is False for item in retained_manifest)


def test_explicit_raw_path_must_stay_under_external_input_root(tmp_path):
    _, input_root, _ = _write_workspace_config(tmp_path)
    outside = tmp_path / "outside.md"
    outside.write_text("outside", encoding="utf-8")

    with pytest.raises(WorkspaceConfigError, match="路径不在允许范围内"):
        _validated_raw_path(outside, input_root)


def test_explicit_non_text_input_requires_prior_ai_or_ocr_normalization(tmp_path):
    _, input_root, raw_root = _write_workspace_config(tmp_path)
    image = raw_root / "requirement.png"
    image.write_bytes(b"not-an-image")

    with pytest.raises(ValueError, match="AI/OCR"):
        _validated_raw_path(image, input_root)


def test_normalized_prd_input_generates_only_design_scaffold(tmp_path):
    config_path, input_root, _ = _write_workspace_config(tmp_path)
    normalized_root = input_root / "normalized-prd-input"
    normalized_root.mkdir()
    (normalized_root / "reviewed.md").write_text("# 已归一化需求\n用户查询服务状态。", encoding="utf-8")
    configure_workspace(config_path)
    generate_design_artifacts()

    assert (tmp_path / "generated" / "bdd-design-scaffold" / "reviewed.feature").exists()
    assert not (tmp_path / "generated" / "clarification" / "reviewed.md").exists()


def test_design_generation_reuses_explicit_workspace_for_manifest_recording(tmp_path, monkeypatch):
    config_path, _, raw_root = _write_workspace_config(tmp_path)
    (raw_root / "search.md").write_text("用户查询商品。", encoding="utf-8")
    configure_workspace(config_path)
    workspace = load_workspace_config()

    def fail_if_workspace_is_reloaded():
        raise AssertionError("explicit workspace must be reused")

    monkeypatch.setattr(
        "bdd_framework.infrastructure.manifest.load_workspace_config",
        fail_if_workspace_is_reloaded,
    )

    results = generate_design_artifacts(workspace=workspace)

    assert len(results) == 3


@pytest.mark.parametrize("name", ["../escaped", "/tmp/escaped", "nested\\escaped", ".."])
def test_design_artifact_name_cannot_escape_generated_directories(tmp_path, name):
    config_path, _, raw_root = _write_workspace_config(tmp_path)
    raw = raw_root / "requirement.md"
    raw.write_text("用户查询商品。", encoding="utf-8")
    configure_workspace(config_path)

    with pytest.raises(ValueError, match="安全的单段文件名"):
        generate_design_artifacts(raw=raw, name=name)

    assert not (tmp_path / "escaped.md").exists()


def test_design_generation_rejects_duplicate_batch_output_names(tmp_path):
    config_path, _, raw_root = _write_workspace_config(tmp_path)
    (raw_root / "first").mkdir()
    (raw_root / "second").mkdir()
    (raw_root / "first" / "requirement.md").write_text("需求一", encoding="utf-8")
    (raw_root / "second" / "requirement.md").write_text("需求二", encoding="utf-8")
    configure_workspace(config_path)

    with pytest.raises(ValueError, match="设计产物名称冲突"):
        generate_design_artifacts()

    assert not (tmp_path / "generated" / "clarification" / "requirement.md").exists()
