"""Generate external clarification, normalized PRD, and design-state BDD scaffolds."""

import argparse
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from bdd_framework.ai_pipeline import generate_bdd, generate_clarification, generate_prd
from bdd_framework.artifact_config import (
    output_clarification_dir,
    output_design_feature_dir,
    output_normalized_prd_dir,
    raw_requirement_input_paths,
)
from bdd_framework.generation_manifest import record_generated
from bdd_framework.workspace_config import configure_workspace, ensure_within, load_workspace_config


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate external AI-BDD design artifacts.")
    parser.add_argument("raw", nargs="?", help="Optional raw requirement text/Markdown file under input_root.")
    parser.add_argument("--name", help="Output artifact name; defaults to raw file stem.")
    parser.add_argument("--config", help="Absolute path to the external workspace config.")
    parser.add_argument("--project-fixtures", action="store_true", help="Use repository fixtures explicitly.")
    args = parser.parse_args()
    configure_workspace(args.config, project_fixtures=args.project_fixtures)
    config = load_workspace_config()

    raw_files = [_validated_raw_path(Path(args.raw), config.input_root)] if args.raw else _configured_raw_files()
    if not raw_files:
        raise FileNotFoundError("未发现可处理的外置文本/Markdown 需求输入")

    generated: list[Path] = []
    for raw_path in raw_files:
        name = args.name or raw_path.stem
        clarification = output_clarification_dir() / f"{name}.md"
        prd = output_normalized_prd_dir() / f"{name}.md"
        bdd = output_design_feature_dir() / f"{name}.feature"
        generate_clarification(raw_path, clarification)
        generate_prd(raw_path, clarification, prd)
        generate_bdd(prd, bdd)
        generated.extend([clarification, prd, bdd])
        print(f"clarification: {clarification}")
        print(f"normalized PRD: {prd}")
        print(f"design BDD: {bdd}")
    record_generated(generated, "ai_design_artifact", cleanup=False)


def _configured_raw_files() -> list[Path]:
    files: list[Path] = []
    for path in raw_requirement_input_paths():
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


if __name__ == "__main__":
    main()
