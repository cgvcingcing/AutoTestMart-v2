"""Generate reviewable design scaffolds from external text inputs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from bdd_framework.ai_pipeline import generate_bdd, generate_clarification, generate_prd
from bdd_framework.artifact_config import (
    normalized_prd_input_paths,
    output_clarification_dir,
    output_design_feature_dir,
    output_normalized_prd_dir,
    raw_requirement_input_paths,
)
from bdd_framework.generation_manifest import record_generated
from bdd_framework.workspace_config import ensure_within, load_workspace_config


@dataclass(frozen=True)
class DesignArtifactResult:
    kind: str
    path: Path


def generate_design_artifacts(raw: Path | None = None, name: str | None = None) -> list[DesignArtifactResult]:
    """Generate external clarification, normalized PRD, and BDD scaffold artifacts."""
    config = load_workspace_config()
    raw_files = [_validated_raw_path(raw, config.input_root)] if raw else _configured_raw_files()
    normalized_files = [] if raw else _configured_normalized_files()
    if not raw_files and not normalized_files:
        raise FileNotFoundError("未发现可处理的外置原始需求或 normalized PRD 输入")

    results: list[DesignArtifactResult] = []
    for raw_path in raw_files:
        artifact_name = name or raw_path.stem
        clarification = output_clarification_dir() / f"{artifact_name}.md"
        prd = output_normalized_prd_dir() / f"{artifact_name}.md"
        bdd = output_design_feature_dir() / f"{artifact_name}.feature"
        generate_clarification(raw_path, clarification)
        generate_prd(raw_path, clarification, prd)
        generate_bdd(prd, bdd)
        results.extend([
            DesignArtifactResult("clarification", clarification),
            DesignArtifactResult("normalized PRD", prd),
            DesignArtifactResult("design BDD scaffold", bdd),
        ])
    for prd_path in normalized_files:
        artifact_name = name or prd_path.stem
        bdd = output_design_feature_dir() / f"{artifact_name}.feature"
        generate_bdd(prd_path, bdd)
        results.append(DesignArtifactResult("design BDD scaffold", bdd))

    record_generated([item.path for item in results], "ai_design_artifact", cleanup=False)
    return results


def _configured_raw_files() -> list[Path]:
    return _configured_text_files(raw_requirement_input_paths())


def _configured_normalized_files() -> list[Path]:
    return _configured_text_files(normalized_prd_input_paths())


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
