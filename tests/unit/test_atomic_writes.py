from pathlib import Path

import pytest

from bdd_framework.infrastructure.files import atomic_write_text
from bdd_framework.infrastructure.runs import new_run_id, validate_run_id


def test_atomic_write_replaces_complete_file(tmp_path):
    path = tmp_path / "state.yaml"
    path.write_text("old\n", encoding="utf-8")

    atomic_write_text(path, "new\n")

    assert path.read_text(encoding="utf-8") == "new\n"
    assert list(tmp_path.glob(".state.yaml.*.tmp")) == []


def test_atomic_write_preserves_previous_file_when_replace_fails(tmp_path, monkeypatch):
    path = tmp_path / "state.yaml"
    path.write_text("old\n", encoding="utf-8")
    monkeypatch.setattr(
        "bdd_framework.infrastructure.files.os.replace",
        lambda source, target: (_ for _ in ()).throw(OSError("replace failed")),
    )

    with pytest.raises(OSError, match="replace failed"):
        atomic_write_text(path, "partial\n")

    assert path.read_text(encoding="utf-8") == "old\n"
    assert list(tmp_path.glob(".state.yaml.*.tmp")) == []


def test_run_identity_is_path_safe_and_unique():
    first = new_run_id()
    second = new_run_id()

    assert validate_run_id(first) == first
    assert first != second
    with pytest.raises(ValueError, match="invalid run_id"):
        validate_run_id("../escape")
