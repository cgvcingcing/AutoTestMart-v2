"""Generate and load reviewable mappings from design scenarios to API operations."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bdd_framework.assertion_classifier import (
    API_INDIRECT_SCOPE,
    API_SCOPE,
    E2E_PENDING_SCOPE,
    UNRESOLVED_SCOPE,
    classify_scenario,
)
from bdd_framework.generation_manifest import record_generated
from bdd_framework.openapi_index import OpenApiOperation, build_operation_index
from bdd_framework.openapi_naming import build_operation_key_map, operation_identity
from bdd_framework.scenario_parser import ScenarioSummary, parse_feature_file
from bdd_framework.trace_matrix import match_scenario_to_operations
from bdd_framework.yaml_utils import dump_yaml, load_yaml


BINDING_VERSION = "1.0"
REVIEW_STATUSES = {"candidate", "confirmed", "blocked", "not_applicable"}


@dataclass(frozen=True)
class BindingGenerationResult:
    """One generated or refreshed binding document."""

    path: Path
    binding_count: int
    confirmed_count: int
    blocked_count: int


def generate_bindings(
    design_feature_dir: Path,
    binding_dir: Path,
    operations: list[OpenApiOperation] | None = None,
) -> list[BindingGenerationResult]:
    """Generate candidate bindings while preserving confirmed human decisions."""
    operations = build_operation_index() if operations is None else operations
    operation_keys = build_operation_key_map(operations)
    results: list[BindingGenerationResult] = []
    if not design_feature_dir.exists():
        return results

    for feature_path in sorted(design_feature_dir.rglob("*.feature")):
        relative = feature_path.relative_to(design_feature_dir)
        binding_path = binding_dir / relative.with_suffix(".bindings.yaml")
        existing = _existing_bindings(binding_path)
        bindings = [
            _build_binding(scenario, operations, operation_keys, existing.get(scenario.scenario_id))
            for scenario in parse_feature_file(feature_path)
        ]
        document = {
            "version": BINDING_VERSION,
            "source_feature": str(feature_path.resolve()),
            "bindings": bindings,
        }
        dump_yaml(binding_path, document)
        record_generated([binding_path], "scenario_binding", cleanup=False)
        results.append(
            BindingGenerationResult(
                path=binding_path,
                binding_count=len(bindings),
                confirmed_count=sum(item["binding_status"] == "confirmed" for item in bindings),
                blocked_count=sum(item["binding_status"] == "blocked" for item in bindings),
            )
        )
    return results


def load_binding_documents(binding_dir: Path) -> list[tuple[Path, dict[str, Any]]]:
    """Load all binding documents and perform structural validation."""
    documents: list[tuple[Path, dict[str, Any]]] = []
    if not binding_dir.exists():
        return documents
    for path in sorted(binding_dir.rglob("*.bindings.yaml")):
        document = load_yaml(path)
        validate_binding_document(document, path)
        documents.append((path, document))
    return documents


def validate_binding_document(document: Any, path: Path | None = None) -> None:
    """Validate the stable minimum contract used by the compiler and reports."""
    source = str(path) if path else "binding document"
    if not isinstance(document, dict) or document.get("version") != BINDING_VERSION:
        raise ValueError(f"{source}: binding version 必须为 {BINDING_VERSION}")
    bindings = document.get("bindings")
    if not isinstance(bindings, list):
        raise ValueError(f"{source}: bindings 必须为数组")
    seen: set[str] = set()
    for index, binding in enumerate(bindings):
        if not isinstance(binding, dict):
            raise ValueError(f"{source}: bindings[{index}] 必须为对象")
        scenario = binding.get("scenario") or {}
        scenario_id = scenario.get("scenario_id", "")
        if scenario_id and scenario_id in seen:
            raise ValueError(f"{source}: scenario_id 重复：{scenario_id}")
        if scenario_id:
            seen.add(scenario_id)
        status = binding.get("binding_status")
        if status not in REVIEW_STATUSES:
            raise ValueError(f"{source}: 非法 binding_status：{status}")
        if not isinstance(binding.get("operations", []), list):
            raise ValueError(f"{source}: operations 必须为数组")


def _build_binding(
    scenario: ScenarioSummary,
    operations: list[OpenApiOperation],
    operation_keys: dict[tuple[str, str, str], str],
    existing: dict[str, Any] | None,
) -> dict[str, Any]:
    classification = classify_scenario(scenario)
    matches = (
        match_scenario_to_operations(scenario, operations)
        if classification.scope in {API_SCOPE, API_INDIRECT_SCOPE}
        else []
    )
    candidates = [_candidate(operation, confidence, reason, operation_keys) for operation, confidence, reason in matches]
    status = _initial_status(classification.scope, candidates)
    unresolved = list(classification.reasons) if classification.scope == UNRESOLVED_SCOPE else []
    if classification.scope in {API_SCOPE, API_INDIRECT_SCOPE} and not candidates:
        status = "blocked"
        unresolved.append("未匹配到 OpenAPI operation 候选")

    binding: dict[str, Any] = {
        "requirement": {"requirement_ids": scenario.requirement_ids},
        "scenario": {
            "scenario_id": scenario.scenario_id,
            "name": scenario.scenario_name,
            "feature_name": scenario.feature_name,
            "source_file": scenario.feature_file,
            "kind": scenario.scenario_kind,
            "tags": scenario.tags,
            "steps": scenario.steps,
        },
        "automation_scope": classification.scope,
        "scope_reasons": classification.reasons,
        "binding_status": status,
        "operation_candidates": candidates,
        "operations": [],
        "examples": scenario.examples,
        "review": {
            "confirmed_by": "",
            "confirmed_at": "",
            "notes": "",
        },
        "unresolved": unresolved,
    }

    if existing and existing.get("binding_status") == "confirmed":
        binding["binding_status"] = "confirmed"
        binding["operations"] = existing.get("operations", [])
        binding["examples"] = existing.get("examples", scenario.examples)
        binding["review"] = existing.get("review", binding["review"])
        binding["unresolved"] = existing.get("unresolved", [])
    return binding


def _candidate(
    operation: OpenApiOperation,
    confidence: str,
    reason: str,
    operation_keys: dict[tuple[str, str, str], str],
) -> dict[str, Any]:
    key = operation_keys[operation_identity(operation)]
    return {
        "operation_id": operation.operation_id,
        "method": operation.method,
        "path": operation.path,
        "openapi_file": operation.openapi_file,
        "confidence": confidence,
        "match_reason": reason,
        "suggested_case_id": f"api.{key}",
        "suggested_dataset_id": f"api.{key}.positive",
    }


def _initial_status(scope: str, candidates: list[dict[str, Any]]) -> str:
    if scope == E2E_PENDING_SCOPE:
        return "not_applicable"
    if scope == UNRESOLVED_SCOPE:
        return "blocked"
    return "candidate" if candidates else "blocked"


def _existing_bindings(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    document = load_yaml(path)
    validate_binding_document(document, path)
    return {
        item.get("scenario", {}).get("scenario_id", ""): item
        for item in document.get("bindings", [])
        if item.get("scenario", {}).get("scenario_id")
    }
