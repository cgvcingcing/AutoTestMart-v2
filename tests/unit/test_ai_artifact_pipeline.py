from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

from bdd_framework.generation_manifest import load_manifest, record_generated
from bdd_framework.workspace_config import WorkspaceConfigError
from scripts.clean_ai_bdd_artifacts import main as clean_main
from scripts.run_ai_artifact_pipeline import _validated_raw_path, main


def _write_workspace_config(tmp_path: Path) -> tuple[Path, Path, Path]:
    input_root = tmp_path / "inputs"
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
                "version": "1.0",
                "workspace": {
                    "input_root": str(input_root),
                    "generated_root": str(tmp_path / "generated"),
                    "runtime_root": str(tmp_path / "runtime"),
                    "report_root": str(tmp_path / "reports"),
                },
                "inputs": {
                    "openapi": ["openapi"],
                    "raw_requirements": ["raw-requirements"],
                },
                "outputs": {
                    "clarification": "clarification",
                    "normalized_prd": "normalized-prd",
                    "bdd_design": "bdd-design",
                },
                "environment": {"base_url": "http://example.test", "headers": {}},
                "behavior": {"allow_project_fallback": False},
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    return config_path, input_root, raw_root


def test_pipeline_reads_only_external_text_and_generates_design_bdd(tmp_path, monkeypatch):
    config_path, _, raw_root = _write_workspace_config(tmp_path)
    (raw_root / "search.md").write_text("用户可以搜索商品。", encoding="utf-8")
    (raw_root / "screenshot.png").write_bytes(b"not-an-image")
    monkeypatch.setattr(sys, "argv", ["run_ai_artifact_pipeline.py", "--config", str(config_path)])

    main()

    generated_root = tmp_path / "generated"
    assert (generated_root / "clarification" / "search.md").exists()
    assert (generated_root / "normalized-prd" / "search.md").exists()
    feature_path = generated_root / "bdd-design" / "search.feature"
    feature = feature_path.read_text(encoding="utf-8")
    assert "@SCN-DRAFT-001" in feature
    assert "@unresolved" in feature
    assert "执行接口用例" not in feature
    assert "case_id" not in feature
    assert "JSONPath" not in feature
    assert not (generated_root / "bdd-design" / "screenshot.feature").exists()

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
    monkeypatch.setattr(
        sys,
        "argv",
        ["clean_ai_bdd_artifacts.py", "--config", str(config_path)],
    )

    clean_main()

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
