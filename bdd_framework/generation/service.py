"""Controlled synthetic data generation orchestration.

生成逻辑全部由 Misata 引擎实现：spec 就是 Misata 原生 ``misata.yaml``（或带
``mimic`` 块、锚定真实数据的 spec），本模块只负责把产物写进约定目录、汇总
映射模板和记录运行历史。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bdd_framework.config.workspace import WorkspaceConfig, WorkspaceConfigError, ensure_within
from bdd_framework.generation.mapping import build_templates_document, load_mapping_sidecar
from bdd_framework.infrastructure.files import atomic_write_text
from bdd_framework.infrastructure.yaml import dump_yaml, load_yaml

SPECS_DIR = "specs"
TABLES_DIR = "tables"
ORACLE_DIR = "oracle"
ANCHORS_DIR = "anchors"
TEMPLATES_FILE = "templates.yaml"
RUNS_FILE = "runs.yaml"
SPEC_SUFFIX = ".spec.yaml"
MAPPING_SUFFIX = ".mapping.yaml"
RUN_HISTORY_LIMIT = 50

ENGINE_IMPORT_ERROR = "受控造数引擎需要安装 autotestmart[generator]（pip install 'autotestmart[generator]'）"


@dataclass
class GenerationResult:
    name: str
    spec_path: Path
    mode: str
    seed: int | None
    tables: list[str] = field(default_factory=list)


def generate_controlled_data(
    workspace: WorkspaceConfig,
    *,
    spec: str | None = None,
    seed: int | None = None,
) -> list[GenerationResult]:
    """按 spec 生成受控测试数据并写入 inputs.generated_data 目录。

    不带 ``spec`` 时是完整重建：先清空 tables/ 与 oracle/ 的旧产物，再生成全部 spec。
    带 ``spec`` 时只重新生成该 spec；如目标表文件归属其他 spec 则拒绝覆盖。
    """
    roots = workspace.generated_data_inputs()
    if not roots:
        raise WorkspaceConfigError("inputs.generated_data 未配置，无法执行受控造数")
    if len(roots) > 1:
        raise WorkspaceConfigError("inputs.generated_data 只允许配置一个受控造数目录")
    root = roots[0]
    specs_dir = root / SPECS_DIR
    spec_paths = sorted(specs_dir.glob(f"*{SPEC_SUFFIX}")) if specs_dir.is_dir() else []
    if not spec_paths:
        raise WorkspaceConfigError(f"受控造数目录缺少 spec：{specs_dir}/*{SPEC_SUFFIX}")
    selected = spec_paths
    if spec:
        selected = [path for path in spec_paths if path.name[: -len(SPEC_SUFFIX)] == spec]
        if not selected:
            raise WorkspaceConfigError(f"未找到造数 spec：{specs_dir / f'{spec}{SPEC_SUFFIX}'}")

    plans = [
        (path.name[: -len(SPEC_SUFFIX)], path, _load_spec_raw(path))
        for path in selected
    ]
    _reject_table_collisions(plans)
    if spec:
        planned_now: set[str] = set()
        for _, spec_path, raw in plans:
            planned_now.update(_planned_stems(spec_path, raw))
        _reject_foreign_tables(root, spec, planned_now)
    else:
        _wipe_derived_outputs(root)

    try:
        import misata
    except ImportError as exc:  # pragma: no cover - depends on optional extra
        raise ImportError(ENGINE_IMPORT_ERROR) from exc
    engine_version = str(getattr(misata, "__version__", "unknown"))

    (root / TABLES_DIR).mkdir(parents=True, exist_ok=True)
    results: list[GenerationResult] = []
    records: list[dict[str, Any]] = []
    for name, spec_path, raw in plans:
        result, record = _generate_spec(misata, root, spec_path, name, raw=raw, seed=seed)
        record["engine_version"] = engine_version
        results.append(result)
        records.append(record)

    _write_templates_document(root)
    _append_run_records(root, records)
    return results


def _load_spec_raw(spec_path: Path) -> dict[str, Any]:
    raw = load_yaml(spec_path)
    if not isinstance(raw, dict):
        raise WorkspaceConfigError(f"造数 spec 必须是对象：{spec_path}")
    return raw


def _planned_stems(spec_path: Path, raw: dict[str, Any]) -> set[str]:
    """Compute the table file stems a spec will write, without running the engine."""
    mimic_block = raw.get("mimic")
    if isinstance(mimic_block, dict):
        anchor_ref = str(mimic_block.get("anchor", "")).strip()
        if anchor_ref:
            return {Path(anchor_ref).stem}
        raise WorkspaceConfigError(f"mimic spec 缺少 anchor：{spec_path}")
    return {str(table) for table in (raw.get("tables") or {})}


def _reject_table_collisions(plans: list[tuple[str, Path, dict[str, Any]]]) -> None:
    owner: dict[str, str] = {}
    for name, spec_path, raw in plans:
        for stem in sorted(_planned_stems(spec_path, raw)):
            previous = owner.get(stem)
            if previous is not None and previous != name:
                raise WorkspaceConfigError(
                    f"造数 spec 表名冲突：{stem} 同时由 {previous} 与 {name} 生成；"
                    "请调整 spec 内表名或锚定文件名后重试"
                )
            owner[stem] = name


def _reject_foreign_tables(root: Path, spec: str, planned: set[str]) -> None:
    owners = _table_owners(root)
    tables_dir = root / TABLES_DIR
    for stem in sorted(planned):
        if not (tables_dir / f"{stem}.csv").exists():
            continue
        owner = owners.get(f"{TABLES_DIR}/{stem}.csv")
        if owner is not None and owner != spec:
            raise WorkspaceConfigError(
                f"表 {stem} 当前由 spec {owner} 生成；要调整表归属，请执行完整重建（不带 --spec）"
            )


def _table_owners(root: Path) -> dict[str, str]:
    """Map each table file to the spec that most recently wrote it."""
    runs_path = root / RUNS_FILE
    if not runs_path.exists():
        return {}
    existing = load_yaml(runs_path)
    runs = existing.get("runs", []) if isinstance(existing, dict) else []
    owners: dict[str, str] = {}
    for run in reversed(runs):
        if not isinstance(run, dict):
            continue
        for table in run.get("tables", []) or []:
            owners.setdefault(str(table), str(run.get("name", "")))
    return owners


def _wipe_derived_outputs(root: Path) -> None:
    tables_dir = root / TABLES_DIR
    if tables_dir.is_dir():
        for stale in tables_dir.glob("*.csv"):
            stale.unlink()
    oracle_dir = root / ORACLE_DIR
    if oracle_dir.is_dir():
        for stale in oracle_dir.glob("*.json"):
            stale.unlink()


def _generate_spec(
    engine: Any,
    root: Path,
    spec_path: Path,
    name: str,
    *,
    raw: dict[str, Any],
    seed: int | None,
) -> tuple[GenerationResult, dict[str, Any]]:
    mimic_block = raw.get("mimic")
    if isinstance(mimic_block, dict):
        mode = "mimic"
        file_seed = _optional_seed(mimic_block.get("seed"))
        effective_seed = file_seed if file_seed is not None else seed
        tables = engine.mimic(
            str(_resolve_anchor(root, spec_path, mimic_block)),
            rows=_mimic_rows(spec_path, mimic_block),
            seed=effective_seed,
        )
    else:
        mode = "schema"
        file_seed = _optional_seed(raw.get("seed"))
        effective_seed = file_seed if file_seed is not None else (seed if seed is not None else 42)
        schema = engine.load_yaml_schema(str(spec_path), seed=effective_seed)
        tables = engine.generate_from_schema(schema)
        _write_oracle_report(engine, root, name, tables, schema, effective_seed)

    tables_dir = root / TABLES_DIR
    written: list[str] = []
    for table_name, frame in tables.items():
        target = tables_dir / f"{table_name}.csv"
        frame.to_csv(target, index=False)
        written.append(str(target.relative_to(root)))
    return (
        GenerationResult(name=name, spec_path=spec_path, mode=mode, seed=effective_seed, tables=written),
        {
            "name": name,
            "spec": str(spec_path.relative_to(root)),
            "mode": mode,
            "seed": effective_seed,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "tables": written,
        },
    )


def _resolve_anchor(root: Path, spec_path: Path, block: dict[str, Any]) -> Path:
    anchor_ref = str(block.get("anchor", "")).strip()
    if not anchor_ref:
        raise WorkspaceConfigError(f"mimic spec 缺少 anchor：{spec_path}")
    anchor = ensure_within(root / anchor_ref, (root,))
    if not anchor.is_file():
        raise WorkspaceConfigError(f"mimic 锚定文件不存在：{anchor}")
    return anchor


def _mimic_rows(spec_path: Path, block: dict[str, Any]) -> int:
    rows = block.get("rows")
    if not isinstance(rows, int) or isinstance(rows, bool) or rows < 1:
        raise WorkspaceConfigError(f"mimic spec 的 rows 必须是正整数：{spec_path}")
    return rows


def _optional_seed(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _write_oracle_report(engine: Any, root: Path, name: str, tables: Any, schema: Any, seed: int | None) -> None:
    oracle_dir = root / ORACLE_DIR
    oracle_dir.mkdir(parents=True, exist_ok=True)
    report = engine.build_oracle_report(tables, schema, seed=seed)
    path = oracle_dir / f"{name}.json"
    atomic_write_text(path, json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n")


def _write_templates_document(root: Path) -> None:
    specs_dir = root / SPECS_DIR
    sideloads: dict[str, dict[str, Any]] = {}
    for mapping_path in sorted(specs_dir.glob(f"*{MAPPING_SUFFIX}")):
        sideload_name = mapping_path.name[: -len(MAPPING_SUFFIX)]
        sideloads[sideload_name] = load_mapping_sidecar(mapping_path)
    dump_yaml(root / TEMPLATES_FILE, build_templates_document(sideloads))


def _append_run_records(root: Path, records: list[dict[str, Any]]) -> None:
    runs_path = root / RUNS_FILE
    existing = load_yaml(runs_path) if runs_path.exists() else {}
    runs = existing.get("runs", []) if isinstance(existing, dict) else []
    if not isinstance(runs, list):
        runs = []
    runs.extend(records)
    dump_yaml(runs_path, {"runs": runs[-RUN_HISTORY_LIMIT:]})
