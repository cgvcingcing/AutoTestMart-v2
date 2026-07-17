from __future__ import annotations

import os
from types import SimpleNamespace

from bdd_framework.application.execution_service import run_behave
from bdd_framework.config.workspace import load_workspace_config
from bdd_framework.infrastructure.manifest import load_manifest


def test_run_behave_accepts_nested_compiled_features_and_tracks_support(
    workspace_factory,
    monkeypatch,
):
    roots = workspace_factory()
    feature = roots["generated"] / "executable-features" / "nested" / "query.feature"
    feature.parent.mkdir(parents=True)
    feature.write_text("功能: 嵌套可执行用例\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(
        "bdd_framework.application.execution_service.subprocess.run",
        lambda *args, **kwargs: calls.append((args, kwargs)) or SimpleNamespace(returncode=0),
    )

    result = run_behave(dry_run=True, workspace=load_workspace_config())

    assert result.exit_code == 0
    assert calls[0][1]["env"].get("PYTHONPATH") == os.environ.get("PYTHONPATH")
    manifest = load_manifest()
    support_paths = {
        str((roots["generated"] / "executable-features" / "environment.py").resolve()),
        str((roots["generated"] / "executable-features" / "steps" / "api_steps.py").resolve()),
        str((roots["generated"] / "executable-features" / "steps" / "database_steps.py").resolve()),
    }
    assert support_paths <= {
        item["path"]
        for item in manifest["artifacts"]
        if item["category"] == "behave_support"
    }
