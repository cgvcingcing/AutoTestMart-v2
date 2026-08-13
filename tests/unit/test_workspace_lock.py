from __future__ import annotations

import json
import os

import pytest

from bdd_framework.config.workspace import WorkspaceConfigError, load_workspace_config
from bdd_framework.infrastructure.workspace_lock import workspace_lock


def test_workspace_lock_rejects_an_active_owner(workspace_factory):
    workspace_factory()
    workspace = load_workspace_config()
    path = workspace.orchestration_dir() / ".orchestration.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"pid": os.getpid(), "operation": "other task", "started_at": "now"}),
        encoding="utf-8",
    )

    with pytest.raises(WorkspaceConfigError, match="已有 Codex 编排任务运行"):
        with workspace_lock(workspace, "current task"):
            pass


def test_workspace_lock_recovers_a_stale_owner(workspace_factory):
    workspace_factory()
    workspace = load_workspace_config()
    path = workspace.orchestration_dir() / ".orchestration.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"pid": 999_999_999, "operation": "stale task", "started_at": "old"}),
        encoding="utf-8",
    )

    with workspace_lock(workspace, "current task"):
        assert path.is_file()

    assert not path.exists()
