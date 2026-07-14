"""Strict validation for the current Binding document contract."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import ValidationError

from bdd_framework.binding.models import BINDING_VERSION
from bdd_framework.domain import BindingDocument


_REQUIRED_DOCUMENT_FIELDS = {
    "version",
    "schema_version",
    "framework_version",
    "source_feature",
    "bindings",
}


def validate_binding_document(document: Any, path: Path | None = None) -> BindingDocument:
    """Validate one Binding document without compatibility migration or inference."""
    source = str(path) if path else "binding document"
    if not isinstance(document, dict):
        raise ValueError(f"{source}: Binding 文档必须为对象")
    missing = sorted(_REQUIRED_DOCUMENT_FIELDS - set(document))
    if missing:
        raise ValueError(f"{source}: Binding 2.0 缺少字段：{', '.join(missing)}")
    if document.get("version") != BINDING_VERSION or document.get("schema_version") != BINDING_VERSION:
        raise ValueError(
            f"{source}: 仅支持 Binding {BINDING_VERSION}，"
            f"当前 version={document.get('version')!r}、schema_version={document.get('schema_version')!r}"
        )
    try:
        return BindingDocument.model_validate(document)
    except ValidationError as exc:
        details = []
        for error in exc.errors(include_url=False):
            location = ".".join(str(item) for item in error["loc"]) or "<root>"
            details.append(f"{location}: {error['msg']}")
        raise ValueError(f"{source}: Binding 校验失败\n- " + "\n- ".join(details)) from exc
