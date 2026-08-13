"""Persist one Codex-normalized requirement record beside its source materials."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from bdd_framework.config.workspace import (
    NORMALIZED_REQUIREMENT_PATTERN,
    WorkspaceConfig,
    WorkspaceConfigError,
    _requirement_files,
    sha256_file,
)
from bdd_framework.infrastructure.files import atomic_write_text
from bdd_framework.infrastructure.workspace_lock import workspace_lock


def record_normalized_requirement(
    workspace: WorkspaceConfig,
    content_file: Path,
    *,
    now: datetime | None = None,
) -> Path:
    """Wrap reviewed Markdown with source hashes and assign YYYYMMDD-NN.md."""
    with workspace_lock(workspace, "ai record-requirement"):
        return _record_normalized_requirement_unlocked(workspace, content_file, now=now)


def _record_normalized_requirement_unlocked(
    workspace: WorkspaceConfig,
    content_file: Path,
    *,
    now: datetime | None,
) -> Path:
    source = content_file.expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    try:
        content = source.read_text(encoding="utf-8").strip()
    except UnicodeError as exc:
        raise WorkspaceConfigError(f"规范化需求正文必须是 UTF-8 Markdown：{source}") from exc
    if not content:
        raise WorkspaceConfigError("规范化需求正文不能为空")
    originals, _ = _requirement_files(workspace.requirement_scan_paths())
    if not originals:
        raise WorkspaceConfigError("没有可关联的原始需求材料")
    target_root = _normalized_root(workspace)
    current = (now or datetime.now().astimezone()).astimezone()
    prefix = current.strftime("%Y%m%d")
    existing = [
        int(match.group("sequence"))
        for path in target_root.glob(f"{prefix}-*.md")
        if (match := NORMALIZED_REQUIREMENT_PATTERN.fullmatch(path.name))
    ]
    sequence = max(existing, default=0) + 1
    if sequence > 99:
        raise WorkspaceConfigError(f"{prefix} 的规范化需求版本已超过 99 个")
    target = target_root / f"{prefix}-{sequence:02d}.md"
    metadata = {
        "generated_at": current.isoformat(),
        "sources": [
            {"path": str(path.resolve()), "sha256": sha256_file(path)}
            for path in originals
        ],
    }
    from io import StringIO
    import yaml

    buffer = StringIO()
    yaml.safe_dump(metadata, buffer, allow_unicode=True, sort_keys=False)
    atomic_write_text(target, f"---\n{buffer.getvalue()}---\n{content}\n")
    return target


def _normalized_root(workspace: WorkspaceConfig) -> Path:
    raw_inputs = workspace.raw_requirement_inputs()
    roots = [path if path.is_dir() else path.parent for path in raw_inputs if path.exists()]
    if not roots:
        raise WorkspaceConfigError("inputs.raw_requirements 没有可用目录，无法保存规范化需求")
    if len({path.resolve() for path in roots}) != 1:
        raise WorkspaceConfigError("规范化需求要求 inputs.raw_requirements 指向同一个需求材料目录")
    return roots[0] / "normalized"
