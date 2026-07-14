"""Manifest tracking for safely removable generated artifacts."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from bdd_framework.config.workspace import (
    WorkspaceConfig,
    WorkspaceConfigError,
    ensure_within,
    load_workspace_config,
)
from bdd_framework.infrastructure.yaml import dump_yaml, load_yaml


MANIFEST_VERSION = "2.0"


def record_generated(
    paths: Iterable[Path],
    category: str,
    cleanup: bool = True,
    workspace: WorkspaceConfig | None = None,
) -> None:
    """Record generated files after verifying they live in declared output roots.

    Review-managed artifacts such as confirmed scenario bindings are recorded for
    traceability with ``cleanup=False`` so routine regeneration cannot erase
    human decisions.
    """
    config = workspace or load_workspace_config()
    manifest_path = config.generation_manifest_path()
    roots = config.allowed_cleanup_roots()
    manifest = load_manifest(config)
    artifacts = manifest.setdefault("artifacts", [])
    existing = {(item.get("path"), item.get("category")) for item in artifacts if isinstance(item, dict)}
    for path in paths:
        resolved = ensure_within(path, roots)
        key = (str(resolved), category)
        if key in existing:
            continue
        artifacts.append({"path": str(resolved), "category": category, "cleanup": cleanup})
        existing.add(key)
    manifest["version"] = MANIFEST_VERSION
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    dump_yaml(manifest_path, manifest)


def load_manifest(workspace: WorkspaceConfig | None = None) -> dict:
    """Load the active generation manifest."""
    path = (workspace or load_workspace_config()).generation_manifest_path()
    if not path.exists():
        return {"version": MANIFEST_VERSION, "artifacts": []}
    data = load_yaml(path)
    if not isinstance(data, dict):
        raise WorkspaceConfigError(f"generation manifest 必须是对象：{path}")
    if data.get("version") != MANIFEST_VERSION:
        raise WorkspaceConfigError(
            f"generation manifest version 必须为 {MANIFEST_VERSION}：{path}"
        )
    if not isinstance(data.get("artifacts"), list):
        raise WorkspaceConfigError(f"generation manifest artifacts 必须是数组：{path}")
    seen: set[tuple[str, str]] = set()
    for index, artifact in enumerate(data["artifacts"]):
        location = f"{path}: artifacts[{index}]"
        if not isinstance(artifact, dict):
            raise WorkspaceConfigError(f"{location} 必须是对象")
        if set(artifact) != {"path", "category", "cleanup"}:
            raise WorkspaceConfigError(
                f"{location} 字段必须且只能包含 path/category/cleanup"
            )
        if not isinstance(artifact["path"], str) or not artifact["path"].strip():
            raise WorkspaceConfigError(f"{location}.path 必须是非空字符串")
        if not isinstance(artifact["category"], str) or not artifact["category"].strip():
            raise WorkspaceConfigError(f"{location}.category 必须是非空字符串")
        if not isinstance(artifact["cleanup"], bool):
            raise WorkspaceConfigError(f"{location}.cleanup 必须是布尔值")
        key = (artifact["path"], artifact["category"])
        if key in seen:
            raise WorkspaceConfigError(f"{location} 与前序 manifest 记录重复")
        seen.add(key)
    return data
