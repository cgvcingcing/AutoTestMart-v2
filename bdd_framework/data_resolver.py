"""Resolve datasets from project and external business data."""

from __future__ import annotations

from typing import Any

PROTECTED_DATASET_KEYS = {"base_url", "headers", "cookies", "auth"}


class DatasetResolutionError(KeyError):
    """Raised when a dataset cannot be resolved."""


def resolve_external_dataset(
    dataset_id: str,
    case: dict[str, Any] | None,
    external_data: dict[str, Any],
) -> dict[str, Any] | None:
    """Resolve one dataset from external data.

    Supports direct ``datasets`` records and entity/mapping based records.
    """
    template_dataset = _resolve_template_dataset(dataset_id, external_data)
    if template_dataset is not None:
        return _drop_protected_keys(template_dataset)

    datasets = external_data.get("datasets", {}) or {}
    if dataset_id not in datasets:
        return None

    raw_dataset = datasets[dataset_id]
    if not isinstance(raw_dataset, dict):
        return {}

    operation_key = _operation_key(case)
    mappings = external_data.get("operation_mappings", {}) or {}
    mapping = mappings.get(operation_key, {}) if operation_key else {}

    if mapping:
        resolved = _resolve_mapping(raw_dataset, mapping, external_data)
    else:
        resolved = _flatten_dataset(raw_dataset, external_data)

    return _drop_protected_keys(resolved)


def expand_dataset_template_ids(template_id: str, external_data: dict[str, Any]) -> list[str]:
    """Return generated dataset ids for one configured dataset template."""
    template = _get_template(template_id, external_data)
    rows = _template_rows(template, external_data)
    prefix = template.get("dataset_prefix", template_id)
    limit = int(template.get("expand", {}).get("limit", 0) or 0)
    if limit > 0:
        rows = rows[:limit]
    width = max(3, len(str(len(rows))))
    return [f"{prefix}.{index:0{width}d}" for index in range(1, len(rows) + 1)]


def _resolve_template_dataset(dataset_id: str, external_data: dict[str, Any]) -> dict[str, Any] | None:
    for template_id, template in (external_data.get("dataset_templates", {}) or {}).items():
        prefix = template.get("dataset_prefix", template_id)
        prefix_with_dot = f"{prefix}."
        if not dataset_id.startswith(prefix_with_dot):
            continue
        index_part = dataset_id.removeprefix(prefix_with_dot)
        if not index_part.isdigit():
            continue
        index = int(index_part)
        rows = _template_rows(template, external_data)
        limit = int(template.get("expand", {}).get("limit", 0) or 0)
        if limit > 0:
            rows = rows[:limit]
        if index < 1 or index > len(rows):
            raise DatasetResolutionError(f"模板数据集序号超出范围：{dataset_id}")
        return _apply_template_mapping(template, rows[index - 1])
    return None


def _get_template(template_id: str, external_data: dict[str, Any]) -> dict[str, Any]:
    templates = external_data.get("dataset_templates", {}) or {}
    if template_id not in templates:
        raise DatasetResolutionError(f"未找到数据模板：{template_id}")
    template = templates[template_id]
    if not isinstance(template, dict):
        raise DatasetResolutionError(f"数据模板不是对象：{template_id}")
    return template


def _template_rows(template: dict[str, Any], external_data: dict[str, Any]) -> list[dict[str, Any]]:
    source = template.get("source", {}) or {}
    source_name = source.get("name")
    field = source.get("field")
    if not source_name:
        raise DatasetResolutionError(f"数据模板缺少 source.name：{template}")

    tables = external_data.get("tables", {}) or {}
    if source_name in tables:
        rows = tables[source_name]
        return [row for row in rows if isinstance(row, dict)]

    pools = external_data.get("value_pools", {}) or {}
    pool = pools.get(field or source_name)
    if isinstance(pool, list):
        key = field or source_name
        return [{key: value} for value in pool]

    raise DatasetResolutionError(f"数据模板无法找到来源：{source_name}")


def _apply_template_mapping(template: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    mapping = template.get("mapping", {}) or {}
    resolved = {}
    for target_name, rule in mapping.items():
        if isinstance(rule, dict) and "const" in rule:
            resolved[target_name] = rule["const"]
        elif isinstance(rule, str):
            if rule not in row:
                raise DatasetResolutionError(f"模板映射字段不存在：{rule}")
            resolved[target_name] = row[rule]
        else:
            resolved[target_name] = rule
    return resolved


def _operation_key(case: dict[str, Any] | None) -> str | None:
    if not case:
        return None
    openapi = case.get("openapi", {}) or {}
    if all(openapi.get(key) for key in ("source_id", "operation_id", "method", "path")):
        return ":".join(str(openapi[key]) for key in ("source_id", "operation_id", "method", "path"))
    return openapi.get("operation_id") or openapi.get("path") or case.get("id")


def _resolve_mapping(
    dataset: dict[str, Any],
    mapping: dict[str, Any],
    external_data: dict[str, Any],
) -> dict[str, Any]:
    context = _build_context(dataset, external_data)
    resolved = {}
    for target_name, expression in mapping.items():
        resolved[target_name] = _resolve_expression(expression, context)
    return resolved


def _flatten_dataset(dataset: dict[str, Any], external_data: dict[str, Any]) -> dict[str, Any]:
    if "entity" not in dataset:
        values = dataset.get("values")
        if isinstance(values, dict):
            merged = dict(dataset)
            merged.pop("values", None)
            merged.update(values)
            return merged
        return dict(dataset)

    context = _build_context(dataset, external_data)
    entity = context.get("entity", {})
    values = context.get("values", {})
    aliases = external_data.get("aliases", {}) or {}
    flattened = {
        alias_name: entity[standard_name]
        for alias_name, standard_name in aliases.items()
        if standard_name in entity
    }
    flattened.update(values)
    for key, value in dataset.items():
        if key not in {"entity", "values"}:
            flattened[key] = value
    return flattened


def _build_context(dataset: dict[str, Any], external_data: dict[str, Any]) -> dict[str, Any]:
    context = dict(dataset)
    values = dataset.get("values", {})
    context["values"] = values if isinstance(values, dict) else {}
    entity_ref = dataset.get("entity")
    context["entity"] = _resolve_entity(entity_ref, external_data) if entity_ref else {}
    return context


def _resolve_entity(entity_ref: str, external_data: dict[str, Any]) -> dict[str, Any]:
    value = _lookup_path(external_data.get("entities", {}) or {}, entity_ref)
    if not isinstance(value, dict):
        raise DatasetResolutionError(f"业务实体不是对象：{entity_ref}")
    return value


def _resolve_expression(expression: Any, context: dict[str, Any]) -> Any:
    if not isinstance(expression, str):
        return expression
    return _lookup_path(context, expression)


def _lookup_path(data: dict[str, Any], path: str) -> Any:
    current: Any = data
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            raise DatasetResolutionError(f"无法解析数据路径：{path}")
        current = current[part]
    return current


def _drop_protected_keys(dataset: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in dataset.items() if key not in PROTECTED_DATASET_KEYS}
