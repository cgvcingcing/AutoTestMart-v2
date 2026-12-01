from __future__ import annotations

import json
import os
import time

import pytest

from bdd_framework.infrastructure.workspace_lock import DirectoryLockError, directory_lock


def test_directory_lock_rejects_an_active_owner(tmp_path):
    path = tmp_path / ".orchestration.lock"
    path.write_text(
        json.dumps({"pid": os.getpid(), "operation": "other task", "started_at": "now"}),
        encoding="utf-8",
    )

    with pytest.raises(DirectoryLockError, match="当前目录已有任务正在写入"):
        with directory_lock(tmp_path, "current task"):
            pass


def test_directory_lock_recovers_a_stale_owner(tmp_path):
    path = tmp_path / ".orchestration.lock"
    path.write_text(
        json.dumps({"pid": 999_999_999, "operation": "stale task", "started_at": "old"}),
        encoding="utf-8",
    )

    with directory_lock(tmp_path, "current task"):
        assert path.is_file()

    assert not path.exists()


def test_directory_lock_recovers_an_aged_empty_or_corrupt_lock(tmp_path):
    path = tmp_path / ".orchestration.lock"
    path.write_text("", encoding="utf-8")
    past = time.time() - 30
    os.utime(path, (past, past))

    with directory_lock(tmp_path, "current task"):
        assert path.is_file()
        assert json.loads(path.read_text(encoding="utf-8"))["operation"] == "current task"

    assert not path.exists()


def test_directory_lock_cleans_up_if_writing_lock_fails(tmp_path, monkeypatch):
    def broken_dump(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("bdd_framework.infrastructure.workspace_lock.json.dump", broken_dump)

    with pytest.raises(OSError, match="disk full"):
        with directory_lock(tmp_path, "failing task"):
            pass

    assert not (tmp_path / ".orchestration.lock").exists()
