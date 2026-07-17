"""Sync Scenario Outline examples from configured dataset templates."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from bdd_framework.case_loader import expand_dataset_ids, get_case, get_dataset_for_case
from bdd_framework.data_sources import load_external_data


STEP_PATTERN = re.compile(
    r'使用数据集\s+"(?P<dataset>[^"]+)"\s+执行接口用例\s+"(?P<case>[^"]+)"'
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync feature Examples rows from dataset_templates.")
    parser.add_argument(
        "targets",
        nargs="*",
        default=["features/generated", "features/generated_openapi"],
        help="Feature files or directories to sync.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print changes without writing files.")
    parser.add_argument("--strict", action="store_true", help="Fail when a feature has no matching template.")
    args = parser.parse_args()

    feature_files = _collect_feature_files(args.targets)
    changed = []
    skipped = []
    for feature_file in feature_files:
        original = feature_file.read_text(encoding="utf-8")
        updated, feature_skipped = sync_feature_text(original, strict=args.strict)
        skipped.extend(f"{_display_path(feature_file)}: {item}" for item in feature_skipped)
        if updated == original:
            continue
        changed.append(feature_file)
        if not args.dry_run:
            feature_file.write_text(updated, encoding="utf-8")

    action = "would update" if args.dry_run else "updated"
    for feature_file in changed:
        print(f"{action}: {_display_path(feature_file)}")
    if not changed:
        print("no feature examples need sync")
    for item in skipped:
        print(f"skip: {item}")


def sync_feature_text(text: str, strict: bool = False) -> tuple[str, list[str]]:
    """Sync every Examples table that uses one dataset template row."""
    lines = text.splitlines()
    result: list[str] = []
    index = 0
    changed = False
    skipped: list[str] = []

    while index < len(lines):
        match = STEP_PATTERN.search(lines[index])
        if not match:
            result.append(lines[index])
            index += 1
            continue

        block_start = len(result)
        result.append(lines[index])
        dataset_id = match.group("dataset")
        case_id = match.group("case")
        index += 1

        while index < len(lines) and not _is_examples_line(lines[index]):
            result.append(lines[index])
            index += 1

        if index >= len(lines):
            continue

        examples_line = lines[index]
        result.append(examples_line)
        index += 1

        while index < len(lines) and not _is_table_row(lines[index]):
            result.append(lines[index])
            index += 1

        if index >= len(lines):
            continue

        header_line = lines[index]
        header = _parse_table_row(header_line)
        if not header or "dataset_id" not in header or "status_code" not in header:
            continue

        table_indent = header_line[: len(header_line) - len(header_line.lstrip())]
        index += 1
        old_rows: list[str] = []
        while index < len(lines) and _is_table_row(lines[index]):
            old_rows.append(lines[index])
            index += 1

        seed_dataset_id = _seed_dataset_id(dataset_id, header, old_rows)
        template_id = _template_id_for_dataset_or_case(seed_dataset_id, case_id)
        if template_id is None:
            message = f"{case_id} has no matching dataset_template"
            if strict:
                raise KeyError(message)
            skipped.append(message)
            result.append(header_line)
            result.extend(old_rows)
            continue

        new_rows = _build_example_rows(template_id, case_id, header, table_indent)

        result.append(_format_table_row(header, table_indent))
        result.extend(new_rows)
        if old_rows != new_rows or header_line != _format_table_row(header, table_indent):
            changed = True

    updated = "\n".join(result)
    if text.endswith("\n"):
        updated += "\n"
    return (updated if changed else text, skipped)


def _collect_feature_files(targets: list[str]) -> list[Path]:
    feature_files: list[Path] = []
    for target in targets:
        path = Path(target)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        if path.is_dir():
            feature_files.extend(sorted(path.rglob("*.feature")))
        elif path.is_file() and path.suffix == ".feature":
            feature_files.append(path)
    return sorted(dict.fromkeys(feature_files))


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def _build_example_rows(template_id: str, case_id: str, header: list[str], table_indent: str) -> list[str]:
    dataset_ids = expand_dataset_ids(template_id)
    case = get_case(case_id)
    rows = []
    for expanded_dataset_id in dataset_ids:
        dataset = get_dataset_for_case(expanded_dataset_id, case)
        row_data = {
            "case_id": case_id,
            "title": dataset.get("title", ""),
            "dataset_id": expanded_dataset_id,
            "input_summary": dataset.get("input_summary", ""),
            "expected_result": dataset.get("expected_result", ""),
            "coverage": dataset.get("coverage", dataset.get("_method", "")),
            "status_code": dataset.get("expected_status_code", 200),
        }
        rows.append(_format_table_row([_table_cell(row_data.get(column, "")) for column in header], table_indent))
    return rows


def _seed_dataset_id(dataset_id: str, header: list[str], old_rows: list[str]) -> str:
    if not (dataset_id.startswith("<") and dataset_id.endswith(">")):
        return dataset_id
    dataset_index = header.index("dataset_id")
    for row in old_rows:
        cells = _parse_table_row(row)
        if len(cells) > dataset_index and cells[dataset_index]:
            return cells[dataset_index]
    raise KeyError("无法从 Examples 推断 dataset 模板前缀")


def _template_id_for_dataset_or_case(dataset_id: str, case_id: str) -> str | None:
    external_data = load_external_data()
    templates: dict[str, Any] = external_data.get("dataset_templates", {}) or {}
    for template_id, template in templates.items():
        if not isinstance(template, dict):
            continue
        prefix = template.get("dataset_prefix", template_id)
        if dataset_id == template_id or dataset_id.startswith(f"{prefix}."):
            return template_id

    case = get_case(case_id)
    operation_id = (case.get("openapi", {}) or {}).get("operation_id")
    if not operation_id:
        return None
    for template_id, template in templates.items():
        if isinstance(template, dict) and template.get("operation_id") == operation_id:
            return template_id
    return None


def _is_examples_line(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith("例子:") or stripped.startswith("Examples:")


def _is_table_row(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith("|") and stripped.endswith("|")


def _parse_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if not _is_table_row(stripped):
        return []
    return [cell.strip() for cell in stripped.strip("|").split("|")]


def _format_table_row(cells: list[str], indent: str) -> str:
    return f"{indent}| " + " | ".join(str(cell) for cell in cells) + " |"


def _table_cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


if __name__ == "__main__":
    main()
