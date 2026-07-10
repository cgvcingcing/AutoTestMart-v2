from __future__ import annotations

from pathlib import Path

from bdd_framework.artifact_config import generation_manifest_path
from bdd_framework.generation_manifest import load_manifest, record_generated
from bdd_framework.workspace_config import configure_workspace, load_workspace_config


def test_manifest_records_only_declared_output_paths(monkeypatch):
    configure_workspace(project_fixtures=True)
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
