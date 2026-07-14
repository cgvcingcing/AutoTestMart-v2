"""Application service for safely cleaning manifest-tracked artifacts."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
from typing import Callable

from bdd_framework.infrastructure.manifest import MANIFEST_VERSION, load_manifest
from bdd_framework.config.workspace import WorkspaceConfig, WorkspaceConfigError, ensure_within, load_workspace_config
from bdd_framework.infrastructure.yaml import dump_yaml


@dataclass(frozen=True)
class CleanupResult:
    """Summary of one manifest cleanup operation."""

    affected_paths: tuple[Path, ...]
    retained_records: int
    dry_run: bool


def clean_generated_artifacts(
    *,
    dry_run: bool = False,
    emit: Callable[[str], None] | None = None,
    workspace: WorkspaceConfig | None = None,
) -> CleanupResult:
    """Clean only safe, cleanup-enabled records from the active manifest."""
    config = workspace or load_workspace_config()
    roots = tuple(root.resolve() for root in config.allowed_cleanup_roots())
    input_root = config.input_root.resolve()
    manifest = load_manifest(config)
    targets: list[Path] = []
    retained: list[dict] = []
    rejected: list[str] = []

    for item in manifest.get("artifacts", []) or []:
        if not isinstance(item, dict) or not item.get("path"):
            rejected.append(f"无效 manifest 记录：{item!r}")
            continue
        try:
            target = ensure_within(Path(item["path"]), roots)
            if target == input_root or input_root in target.parents:
                raise WorkspaceConfigError(f"拒绝清理输入资产：{target}")
        except (TypeError, WorkspaceConfigError) as exc:
            rejected.append(str(exc))
            continue
        if item.get("cleanup", True) is False:
            retained.append(item)
        else:
            targets.append(target)

    if rejected:
        raise WorkspaceConfigError("manifest 包含不安全路径：\n- " + "\n- ".join(rejected))

    affected: list[Path] = []
    for target in sorted(set(targets), key=lambda value: (len(value.parts), str(value)), reverse=True):
        if not target.exists():
            continue
        _emit(emit, f"{'would remove' if dry_run else 'remove'}: {target}")
        affected.append(target)
        if not dry_run:
            _remove_path(target)
            _prune_empty_parents(target.parent, roots)

    manifest_path = config.generation_manifest_path()
    if not dry_run:
        if retained:
            dump_yaml(
                manifest_path,
                {"version": MANIFEST_VERSION, "artifacts": retained},
            )
        elif manifest_path.exists():
            _emit(emit, f"remove: {manifest_path}")
            manifest_path.unlink()
            affected.append(manifest_path)
            _prune_empty_parents(manifest_path.parent, roots)
    elif manifest_path.exists() and not retained:
        _emit(emit, f"would remove: {manifest_path}")
        affected.append(manifest_path)

    return CleanupResult(tuple(affected), len(retained), dry_run)


def _remove_path(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()


def _prune_empty_parents(path: Path, roots: tuple[Path, ...]) -> None:
    current = path.resolve()
    while current not in roots:
        if not current.exists() or any(current.iterdir()):
            return
        current.rmdir()
        current = current.parent


def _emit(callback: Callable[[str], None] | None, message: str) -> None:
    if callback:
        callback(message)
