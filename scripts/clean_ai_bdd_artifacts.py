"""Safely clean only manifest-tracked AI-BDD generated artifacts."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from bdd_framework.artifact_config import generation_manifest_path
from bdd_framework.generation_manifest import load_manifest
from bdd_framework.workspace_config import (
    WorkspaceConfigError,
    configure_workspace,
    ensure_within,
    load_workspace_config,
)
from bdd_framework.yaml_utils import dump_yaml


def main() -> None:
    parser = argparse.ArgumentParser(description="Clean manifest-tracked AI-BDD generated artifacts.")
    parser.add_argument("--config", help="Absolute path to the external workspace config.")
    parser.add_argument("--project-fixtures", action="store_true", help="Use repository test fixtures explicitly.")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be removed without deleting files.")
    args = parser.parse_args()

    configure_workspace(args.config, project_fixtures=args.project_fixtures)
    config = load_workspace_config()
    manifest = load_manifest()
    roots = config.allowed_cleanup_roots()
    input_root = config.input_root.resolve()
    targets: list[Path] = []
    retained: list[dict] = []
    rejected: list[str] = []

    for item in manifest.get("artifacts", []) or []:
        if not isinstance(item, dict) or not item.get("path"):
            rejected.append(f"无效 manifest 记录：{item!r}")
            continue
        if item.get("cleanup", True) is False:
            retained.append(item)
            continue
        try:
            target = ensure_within(Path(item["path"]), roots)
            if target == input_root or input_root in target.parents:
                raise WorkspaceConfigError(f"拒绝清理输入资产：{target}")
            targets.append(target)
        except WorkspaceConfigError as exc:
            rejected.append(str(exc))

    if rejected:
        raise WorkspaceConfigError("manifest 包含不安全路径：\n- " + "\n- ".join(rejected))

    removed = 0
    for target in sorted(set(targets), key=lambda value: (len(value.parts), str(value)), reverse=True):
        removed += clean_path(target, args.dry_run)

    manifest_path = generation_manifest_path()
    if not args.dry_run:
        if retained:
            dump_yaml(manifest_path, {"version": manifest.get("version", "1.0"), "artifacts": retained})
        elif manifest_path.exists():
            removed += clean_path(manifest_path, dry_run=False)
    elif manifest_path.exists() and not retained:
        removed += clean_path(manifest_path, dry_run=True)

    action = "would remove" if args.dry_run else "removed"
    print(f"{action} {removed} manifest-tracked artifact path(s)")


def clean_path(path: Path, dry_run: bool) -> int:
    """Remove one already-validated path."""
    if not path.exists():
        return 0
    print(f"{'would remove' if dry_run else 'remove'}: {path}")
    if dry_run:
        return 1
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()
    _prune_empty_parents(path.parent)
    return 1


def _prune_empty_parents(path: Path) -> None:
    config = load_workspace_config()
    roots = {root.resolve() for root in config.allowed_cleanup_roots()}
    current = path.resolve()
    while current not in roots:
        if not current.exists() or any(current.iterdir()):
            return
        current.rmdir()
        current = current.parent


if __name__ == "__main__":
    try:
        main()
    except WorkspaceConfigError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
