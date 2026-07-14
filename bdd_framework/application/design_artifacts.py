"""Generate reviewable design scaffolds from external text inputs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from bdd_framework.ai.artifacts import generate_bdd, generate_clarification, generate_prd
from bdd_framework.infrastructure.manifest import record_generated
from bdd_framework.config.workspace import WorkspaceConfig, ensure_within, load_workspace_config


@dataclass(frozen=True)
class DesignArtifactResult:
    kind: str
    path: Path


def generate_design_artifacts(
    raw: Path | None = None,
    name: str | None = None,
    workspace: WorkspaceConfig | None = None,
) -> list[DesignArtifactResult]:
    """Generate external clarification, normalized PRD, and BDD scaffold artifacts."""
    config = workspace or load_workspace_config()
    raw_files = [_validated_raw_path(raw, config.input_root)] if raw else _configured_text_files(config.raw_requirement_inputs())
    normalized_files = [] if raw else _configured_text_files(config.normalized_prd_inputs())
    if not raw_files and not normalized_files:
        raise FileNotFoundError("未发现可处理的外置原始需求或 normalized PRD 输入")
    artifact_names = _artifact_names([*raw_files, *normalized_files], name)

    results: list[DesignArtifactResult] = []
    for raw_path in raw_files:
        artifact_name = artifact_names[raw_path]
        clarification = _artifact_output(config.clarification_dir(), artifact_name, ".md")
        prd = _artifact_output(config.normalized_prd_dir(), artifact_name, ".md")
        bdd = _artifact_output(config.design_feature_scaffold_dir(), artifact_name, ".feature")
        generate_clarification(raw_path, clarification, config)
        generate_prd(raw_path, clarification, prd, config)
        generate_bdd(prd, bdd, config)
        results.extend([
            DesignArtifactResult("clarification", clarification),
            DesignArtifactResult("normalized PRD", prd),
            DesignArtifactResult("design BDD scaffold", bdd),
        ])
    for prd_path in normalized_files:
        artifact_name = artifact_names[prd_path]
        bdd = _artifact_output(config.design_feature_scaffold_dir(), artifact_name, ".feature")
        generate_bdd(prd_path, bdd, config)
        results.append(DesignArtifactResult("design BDD scaffold", bdd))

    record_generated(
        [item.path for item in results],
        "ai_design_artifact",
        cleanup=False,
        workspace=config,
    )
    return results


def _configured_text_files(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for path in paths:
        if path.is_file() and path.suffix.lower() in {".md", ".txt"}:
            files.append(path)
        elif path.is_dir():
            files.extend(sorted(item for item in path.rglob("*") if item.suffix.lower() in {".md", ".txt"}))
    return list(dict.fromkeys(files))


def _validated_raw_path(path: Path, input_root: Path) -> Path:
    resolved = path.expanduser().resolve()
    ensure_within(resolved, (input_root,))
    if resolved.suffix.lower() not in {".md", ".txt"}:
        raise ValueError(f"模板生成器仅支持文本/Markdown；图片等材料需先由 AI/OCR 归一化：{resolved}")
    if not resolved.exists():
        raise FileNotFoundError(resolved)
    return resolved


def _artifact_names(paths: list[Path], requested_name: str | None) -> dict[Path, str]:
    if requested_name is not None and len(paths) != 1:
        raise ValueError("--name 仅允许用于单一显式或配置输入，避免批量产物互相覆盖")
    names: dict[Path, str] = {}
    owners: dict[str, Path] = {}
    for path in paths:
        name = _safe_artifact_name(requested_name if requested_name is not None else path.stem)
        previous = owners.get(name)
        if previous is not None:
            raise ValueError(f"设计产物名称冲突：{previous} 与 {path} 都映射为 {name}")
        owners[name] = path
        names[path] = name
    return names


def _safe_artifact_name(value: str) -> str:
    name = value.strip()
    forbidden = set('<>:"/\\|?*')
    if (
        not name
        or name in {".", ".."}
        or any(character in forbidden or ord(character) < 32 for character in name)
    ):
        raise ValueError("设计产物名称必须是安全的单段文件名，不得包含路径、控制字符或保留字符")
    return name


def _artifact_output(directory: Path, name: str, suffix: str) -> Path:
    return ensure_within(directory / f"{name}{suffix}", (directory,))
