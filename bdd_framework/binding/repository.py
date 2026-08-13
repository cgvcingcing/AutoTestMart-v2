"""Persistence boundary for strictly validated Binding documents."""

from __future__ import annotations

from pathlib import Path
from datetime import datetime, timezone

from bdd_framework.binding.validation import validate_binding_document
from bdd_framework.domain import (
    BindingDocument,
    ScenarioBinding,
    seal_binding_payload,
)
from bdd_framework.infrastructure.yaml import dump_yaml, load_yaml
from bdd_framework.config.workspace import WorkspaceConfig, load_workspace_config
from bdd_framework.infrastructure.workspace_lock import workspace_lock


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


def approve_binding(
    binding_dir: Path,
    scenario_id: str,
    *,
    reviewer: str,
    note: str,
    workspace: WorkspaceConfig | None = None,
) -> tuple[Path, ScenarioBinding]:
    """Atomically seal one reviewed Binding with its current executable content."""
    config = workspace or load_workspace_config()
    with workspace_lock(config, f"binding approve {scenario_id}"):
        return _approve_binding_unlocked(binding_dir, scenario_id, reviewer=reviewer, note=note)


def _approve_binding_unlocked(
    binding_dir: Path,
    scenario_id: str,
    *,
    reviewer: str,
    note: str,
) -> tuple[Path, ScenarioBinding]:
    matches = [
        (path, document, binding)
        for path, document in load_binding_documents(binding_dir)
        for binding in document.bindings
        if binding.scenario.scenario_id == scenario_id
    ]
    if len(matches) != 1:
        raise ValueError(f"必须且只能找到一个 Scenario Binding：{scenario_id}，当前 {len(matches)} 个")
    path, document, binding = matches[0]
    if not binding.operations:
        raise ValueError(f"{scenario_id} 尚未填写 operations，不能确认")
    if binding.unresolved:
        raise ValueError(f"{scenario_id} 仍有未解决项：{binding.unresolved}")
    sealed = seal_binding_payload(
        binding.model_dump(mode="json", exclude_none=True),
        reviewer=reviewer,
        confirmed_at=datetime.now(timezone.utc),
        notes=note,
    )
    index = document.bindings.index(binding)
    document.bindings[index] = ScenarioBinding.model_validate(sealed)
    dump_yaml(path, document.model_dump(mode="json", exclude_none=True))
    return path, document.bindings[index]
