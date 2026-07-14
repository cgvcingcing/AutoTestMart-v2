"""Persistence boundary for strictly validated Binding documents."""

from __future__ import annotations

from pathlib import Path

from bdd_framework.binding.validation import validate_binding_document
from bdd_framework.domain import BindingDocument, ScenarioBinding
from bdd_framework.infrastructure.yaml import load_yaml


def load_binding_documents(binding_dir: Path) -> list[tuple[Path, BindingDocument]]:
    """Load every current-version Binding document under a directory."""
    if not binding_dir.exists():
        return []
    documents: list[tuple[Path, BindingDocument]] = []
    scenario_sources: dict[str, Path] = {}
    for path in sorted(binding_dir.rglob("*.bindings.yaml")):
        document = validate_binding_document(load_yaml(path), path)
        for binding in document.bindings:
            scenario_id = binding.scenario.scenario_id
            if not scenario_id:
                continue
            previous = scenario_sources.get(scenario_id)
            if previous is not None:
                raise ValueError(
                    f"Binding Scenario ID 必须全局唯一：{scenario_id} 同时存在于 {previous} 和 {path}"
                )
            scenario_sources[scenario_id] = path
        documents.append((path, document))
    return documents


def load_existing_bindings(path: Path) -> dict[str, ScenarioBinding]:
    """Return previously reviewed bindings keyed by stable Scenario ID."""
    if not path.exists():
        return {}
    document = validate_binding_document(load_yaml(path), path)
    return {
        item.scenario.scenario_id: item
        for item in document.bindings
        if item.scenario.scenario_id
    }
