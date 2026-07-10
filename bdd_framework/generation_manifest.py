"""Manifest tracking for safely removable generated artifacts."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from bdd_framework.artifact_config import generation_manifest_path
from bdd_framework.workspace_config import ensure_within, load_workspace_config
from bdd_framework.yaml_utils import dump_yaml, load_yaml


def record_generated(paths: Iterable[Path], category: str, cleanup: bool = True) -> None:
    """Record generated files after verifying they live in declared output roots.

    Review-managed artifacts such as confirmed scenario bindings are recorded for
    traceability with ``cleanup=False`` so routine regeneration cannot erase
    human decisions.
    """
    config = load_workspace_config()
    manifest_path = generation_manifest_path()
    roots = config.allowed_cleanup_roots()
    manifest = load_manifest()
    artifacts = manifest.setdefault("artifacts", [])
    existing = {(item.get("path"), item.get("category")) for item in artifacts if isinstance(item, dict)}
    for path in paths:
        resolved = ensure_within(path, roots)
        key = (str(resolved), category)
        if key in existing:
            continue
        artifacts.append({"path": str(resolved), "category": category, "cleanup": cleanup})
        existing.add(key)
    manifest["version"] = "1.0"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    dump_yaml(manifest_path, manifest)


def load_manifest() -> dict:
    """Load the active generation manifest."""
    path = generation_manifest_path()
    if not path.exists():
        return {"version": "1.0", "artifacts": []}
    data = load_yaml(path)
    return data if isinstance(data, dict) else {"version": "1.0", "artifacts": []}
