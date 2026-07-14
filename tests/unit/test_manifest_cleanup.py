from __future__ import annotations

from pathlib import Path

import pytest

from bdd_framework.artifact_cleanup import clean_generated_artifacts
from bdd_framework.artifact_config import generation_manifest_path
from bdd_framework.generation_manifest import load_manifest, record_generated
from bdd_framework.workspace_config import WorkspaceConfigError, configure_workspace, load_workspace_config
from bdd_framework.yaml_utils import dump_yaml


def test_manifest_records_only_declared_output_paths(workspace_factory):
    workspace_factory()
    configure_workspace()
    config = load_workspace_config()
    target = config.generated_root / "cases" / "fixture.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("cases: {}\n", encoding="utf-8")

    record_generated([target], "test")

    manifest = load_manifest()
    assert {item["path"] for item in manifest["artifacts"]} == {str(target.resolve())}
    assert generation_manifest_path().exists()

    target.unlink()
    generation_manifest_path().unlink()


def test_cleanup_retains_review_assets_and_rewrites_manifest(workspace_factory):
    workspace_factory()
    configure_workspace()
    config = load_workspace_config()
    removable = config.generated_root / "cases" / "temporary.yaml"
    retained = config.generated_root / "bindings" / "reviewed.yaml"
    removable.parent.mkdir(parents=True, exist_ok=True)
    retained.parent.mkdir(parents=True, exist_ok=True)
    removable.write_text("cases: {}\n", encoding="utf-8")
    retained.write_text("bindings: []\n", encoding="utf-8")
    record_generated([removable], "temporary")
    record_generated([retained], "review", cleanup=False)

    result = clean_generated_artifacts()

    assert not removable.exists()
    assert retained.exists()
    assert result.retained_records == 1
    assert load_manifest()["artifacts"][0]["path"] == str(retained.resolve())


def test_cleanup_rejects_unsafe_manifest_before_deleting_anything(workspace_factory, tmp_path):
    workspace_factory()
    configure_workspace()
    config = load_workspace_config()
    safe = config.generated_root / "cases" / "safe.yaml"
    safe.parent.mkdir(parents=True, exist_ok=True)
    safe.write_text("cases: {}\n", encoding="utf-8")
    outside = tmp_path / "outside.yaml"
    outside.write_text("keep\n", encoding="utf-8")
    dump_yaml(
        generation_manifest_path(),
        {
            "version": "1.0",
            "artifacts": [
                {"path": str(safe), "category": "safe", "cleanup": True},
                {"path": str(outside), "category": "unsafe", "cleanup": True},
            ],
        },
    )

    with pytest.raises(WorkspaceConfigError, match="不安全路径"):
        clean_generated_artifacts()

    assert safe.exists()
    assert outside.exists()
