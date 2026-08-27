"""Mapping sidecar loading for controlled data generation.

每个造数 spec（``*.spec.yaml``）可搭配一个同名 ``*.mapping.yaml``，把 Misata
生成的表字段映射为框架的 ``dataset_templates``，供 Dataset 批量展开使用。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bdd_framework.infrastructure.yaml import load_yaml


class MappingError(ValueError):
    """Raised when a mapping sidecar is structurally invalid."""


def load_mapping_sidecar(path: Path) -> dict[str, Any]:
    """Load and validate one mapping sidecar, returning its ``templates`` mapping."""
    raw = load_yaml(path)
    if not isinstance(raw, dict):
        raise MappingError(f"映射文件必须是对象：{path}")
    templates = raw.get("templates")
    if templates is None:
        return {}
    if not isinstance(templates, dict):
        raise MappingError(f"映射文件 templates 必须是对象：{path}")
    for template_id, template in templates.items():
        _validate_template(path, str(template_id), template)
    return templates


def build_templates_document(sideloads: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Merge mapping sidecars into one ``dataset_templates`` document."""
    merged: dict[str, Any] = {}
    for source_name, templates in sideloads.items():
        for template_id, template in templates.items():
            if template_id in merged:
                raise MappingError(f"模板 id 冲突：{template_id}（来自 {source_name}）")
            merged[template_id] = template
    return {"dataset_templates": merged}


def _validate_template(path: Path, template_id: str, template: Any) -> None:
    if not isinstance(template, dict):
        raise MappingError(f"模板 {template_id} 必须是对象：{path}")
    prefix = template.get("dataset_prefix")
    if not isinstance(prefix, str) or not prefix.strip():
        raise MappingError(f"模板 {template_id} 缺少非空 dataset_prefix：{path}")
    source = template.get("source")
    if not isinstance(source, dict) or not str(source.get("name", "")).strip():
        raise MappingError(f"模板 {template_id} 缺少 source.name：{path}")
    mapping = template.get("mapping")
    if not isinstance(mapping, dict) or not mapping:
        raise MappingError(f"模板 {template_id} 缺少 mapping：{path}")
    expand = template.get("expand")
    if expand is not None:
        if not isinstance(expand, dict):
            raise MappingError(f"模板 {template_id} expand 必须是对象：{path}")
        limit = expand.get("limit")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            raise MappingError(f"模板 {template_id} expand.limit 必须是正整数：{path}")
