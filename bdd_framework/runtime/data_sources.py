"""External data source loading for API datasets."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from bdd_framework.config.workspace import WorkspaceConfig, load_workspace_config
from bdd_framework.infrastructure.yaml import load_yaml


def load_external_data(
    workspace: WorkspaceConfig | None = None,
    *,
    database_runtime=None,
) -> dict[str, Any]:
    """Load and merge configured external data sources."""
    config = workspace or load_workspace_config()
    env = config.environment()
    merged: dict[str, Any] = {
        "datasets": {},
        "entities": {},
        "aliases": {},
        "operation_mappings": {},
        "value_pools": {},
        "dataset_templates": {},
        "tables": {},
    }
    _merge_data(merged, env)
    config_templates = config.model.dataset_templates
    if config_templates:
        _merge_data(merged, {"dataset_templates": config_templates})
    owns_database_runtime = False
    try:
        for source in env.get("data_sources", []) or []:
            if source.get("type") == "sql_query" and database_runtime is None:
                from bdd_framework.database.runtime import DatabaseRuntime
                database_runtime = DatabaseRuntime(config)
                owns_database_runtime = True
            data = _load_source(source, database_runtime=database_runtime)
            _merge_data(merged, data)
    finally:
        if owns_database_runtime and database_runtime is not None:
            database_runtime.close()
    return merged


def _load_source(source: dict[str, Any], database_runtime=None) -> dict[str, Any]:
    source_type = source.get("type")
    if source_type == "sql_query":
        if database_runtime is None:
            raise RuntimeError("sql_query 数据源缺少数据库运行时")
        query_id = source.get("query_id")
        if not query_id:
            raise ValueError(f"sql_query 数据源缺少 query_id：{source.get('name', '<unknown>')}")
        result = database_runtime.execute(str(query_id), source.get("parameters", {}))
        return _table_data(source.get("table") or source.get("name") or str(query_id), result.rows)

    raw_path = source.get("path")
    if not raw_path:
        raise ValueError(f"外部数据源缺少 path：{source}")
    path = Path(raw_path).expanduser()

    if source_type == "yaml":
        return _load_yaml_file(path)
    if source_type == "yaml_dir":
        return _load_directory(path, ("*.yaml", "*.yml"), _load_yaml_file)
    if source_type == "json":
        return _load_json_file(path)
    if source_type == "json_dir":
        return _load_directory(path, ("*.json",), _load_json_file)
    if source_type == "json_sql_export":
        return _load_json_sql_export(path, source)
    if source_type == "csv":
        return _load_csv_file(path, source)
    if source_type == "csv_dir":
        return _load_table_directory(path, ("*.csv",), _load_csv_file, source)
    if source_type == "excel":
        return _load_excel_file(path, source)
    if source_type == "excel_dir":
        return _load_table_directory(path, ("*.xlsx", "*.xlsm"), _load_excel_file, source)
    raise ValueError(f"不支持的外部数据源类型：{source_type}")


def _load_directory(path: Path, patterns: tuple[str, ...], loader) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"外部数据源目录不存在：{path}")
    if not path.is_dir():
        raise NotADirectoryError(f"外部数据源不是目录：{path}")
    merged: dict[str, Any] = {}
    for pattern in patterns:
        for item in sorted(path.glob(pattern)):
            _merge_data(merged, loader(item))
    return merged


def _load_table_directory(path: Path, patterns: tuple[str, ...], loader, source: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"外部数据源目录不存在：{path}")
    if not path.is_dir():
        raise NotADirectoryError(f"外部数据源不是目录：{path}")
    merged: dict[str, Any] = {}
    for pattern in patterns:
        for item in sorted(path.glob(pattern)):
            item_source = {**source, "path": str(item), "table": item.stem}
            _merge_data(merged, loader(item, item_source))
    return merged


def _load_yaml_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"外部 YAML 数据源不存在：{path}")
    data = load_yaml(path)
    return data if isinstance(data, dict) else {}


def _load_json_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"外部 JSON 数据源不存在：{path}")
    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)
    return data if isinstance(data, dict) else {}


def _load_json_sql_export(path: Path, source: dict[str, Any]) -> dict[str, Any]:
    data = _load_json_file(path)
    table_name = source.get("table") or source.get("name")
    if not table_name:
        raise ValueError(f"json_sql_export 数据源缺少 table/name：{source}")

    rows: list[dict[str, Any]] = []
    for value in data.values():
        if isinstance(value, list):
            rows.extend(item for item in value if isinstance(item, dict))
    value_pools: dict[str, list[Any]] = {}
    for row in rows:
        for key, value in row.items():
            value_pools.setdefault(key, []).append(value)

    return {
        "tables": {table_name: rows},
        "value_pools": value_pools,
    }


def _load_csv_file(path: Path, source: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"外部 CSV 数据源不存在：{path}")

    encoding = source.get("encoding", "utf-8-sig")
    delimiter = source.get("delimiter")
    with path.open("r", encoding=encoding, newline="") as file:
        sample = file.read(4096)
        file.seek(0)
        if delimiter is not None:
            reader = csv.DictReader(file, delimiter=delimiter)
        else:
            try:
                dialect = csv.Sniffer().sniff(sample) if sample else csv.excel
            except csv.Error:
                dialect = csv.excel
            reader = csv.DictReader(file, dialect=dialect)
        rows = [_clean_row(row) for row in reader]

    return _table_data(source.get("table") or source.get("name") or path.stem, rows)


def _load_excel_file(path: Path, source: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"外部 Excel 数据源不存在：{path}")
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ImportError("读取 Excel 数据源需要安装 autotestmart[excel]") from exc

    workbook = load_workbook(path, read_only=True, data_only=True)
    sheet_name = source.get("sheet")
    worksheet = workbook[sheet_name] if sheet_name else workbook[workbook.sheetnames[0]]
    rows_iter = worksheet.iter_rows(values_only=True)
    try:
        headers = next(rows_iter)
    except StopIteration:
        return _table_data(source.get("table") or source.get("name") or path.stem, [])

    field_names = [_normalize_header(value) for value in headers]
    rows: list[dict[str, Any]] = []
    for values in rows_iter:
        row = {
            field_name: value
            for field_name, value in zip(field_names, values)
            if field_name and value is not None
        }
        if row:
            rows.append(row)

    return _table_data(source.get("table") or source.get("name") or path.stem, rows)


def _table_data(table_name: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    value_pools: dict[str, list[Any]] = {}
    for row in rows:
        for key, value in row.items():
            value_pools.setdefault(key, []).append(value)
    return {
        "tables": {table_name: rows},
        "value_pools": value_pools,
    }


def _clean_row(row: dict[str, Any]) -> dict[str, Any]:
    cleaned = {}
    for key, value in row.items():
        field_name = _normalize_header(key)
        if not field_name or value is None:
            continue
        cleaned[field_name] = value.strip() if isinstance(value, str) else value
    return cleaned


def _normalize_header(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _merge_data(target: dict[str, Any], data: dict[str, Any]) -> None:
    for key in ("datasets", "entities", "aliases", "operation_mappings", "value_pools", "dataset_templates", "tables"):
        value = data.get(key, {})
        if not isinstance(value, dict):
            continue
        if key not in target or not isinstance(target[key], dict):
            target[key] = {}
        _deep_merge(target[key], value)


def _deep_merge(target: dict[str, Any], value: dict[str, Any]) -> None:
    for key, item in value.items():
        if isinstance(item, dict) and isinstance(target.get(key), dict):
            _deep_merge(target[key], item)
        else:
            target[key] = item
