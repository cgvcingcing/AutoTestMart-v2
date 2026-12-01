from __future__ import annotations

import pytest

from bdd_framework.infrastructure.files import atomic_write_bytes, atomic_write_text


def test_atomic_write_replaces_complete_file(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("old\n", encoding="utf-8")

    atomic_write_text(path, "new\n")

    assert path.read_text(encoding="utf-8") == "new\n"
    assert list(tmp_path.glob(".state.json.*.tmp")) == []


def test_atomic_write_bytes_writes_exact_payload(tmp_path):
    path = tmp_path / "nested" / "image.bin"
    payload = b"\x89PNG\r\n\x1a\ncontent"

    atomic_write_bytes(path, payload)

    assert path.read_bytes() == payload
    assert list(path.parent.glob(".image.bin.*.tmp")) == []


def test_atomic_write_preserves_previous_file_when_replace_fails(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    path.write_text("old\n", encoding="utf-8")
    monkeypatch.setattr(
        "bdd_framework.infrastructure.files.os.replace",
        lambda source, target: (_ for _ in ()).throw(OSError("replace failed")),
    )

    with pytest.raises(OSError, match="replace failed"):
        atomic_write_text(path, "partial\n")

    assert path.read_text(encoding="utf-8") == "old\n"
    assert list(tmp_path.glob(".state.json.*.tmp")) == []
