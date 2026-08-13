"""Generate and validate reviewable mappings from scenarios to API operations."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from dataclasses import dataclass
from typing import Any, Iterable

from bdd_framework import __version__
from bdd_framework.bdd.classifier import (
    API_INDIRECT_SCOPE,
    API_SCOPE,
    E2E_PENDING_SCOPE,
    UNRESOLVED_SCOPE,
    classify_scenario,
)
from bdd_framework.domain import ASSET_SCHEMA_VERSION, ScenarioBinding
from bdd_framework.infrastructure.manifest import record_generated
from bdd_framework.openapi.index import OpenApiOperation, build_operation_index
from bdd_framework.openapi.naming import build_operation_key_map, operation_identity
from bdd_framework.bdd.parser import ScenarioSummary, parse_feature_file
from bdd_framework.bdd.matcher import match_scenario_to_operations
from bdd_framework.infrastructure.yaml import dump_yaml
from bdd_framework.config.workspace import WorkspaceConfig, ensure_within, load_workspace_config
from bdd_framework.binding.repository import (
    BINDING_VERSION,
    load_existing_bindings,
    validate_binding_document,
)

REVIEW_STATUSES = {"candidate", "confirmed", "blocked", "not_applicable"}


@dataclass(frozen=True)
class BindingGenerationResult:
    path: Path
    binding_count: int
    confirmed_count: int
    blocked_count: int


def generate_bindings(
    design_feature_inputs: Path | Iterable[Path],
    binding_dir: Path,
    operations: list[OpenApiOperation] | None = None,
    workspace: WorkspaceConfig | None = None,
    *,
    preserve_confirmed: bool = True,
) -> list[BindingGenerationResult]:
    """Generate v2 bindings from external design inputs with project-wide ID checks."""
    config = workspace or load_workspace_config()
    binding_dir = ensure_within(binding_dir, (config.generated_root,))
    operations = build_operation_index(workspace=config) if operations is None else operations
    operation_keys = build_operation_key_map(operations)
    results: list[BindingGenerationResult] = []
    feature_records = _discover_features(design_feature_inputs)
    if not feature_records:
        return results

    parsed = [(feature_path, relative, parse_feature_file(feature_path)) for feature_path, relative in feature_records]
    _validate_design_protocol(parsed)
    _validate_global_scenario_ids(parsed)

    for feature_path, relative, scenarios in parsed:
        binding_path = ensure_within(binding_dir / relative.with_suffix(".bindings.yaml"), (binding_dir,))
        existing = load_existing_bindings(binding_path)
        bindings = [
            _build_binding(
                scenario,
                operations,
                operation_keys,
                existing.get(scenario.scenario_id) if preserve_confirmed else None,
                config,
            )
            for scenario in scenarios
        ]
        document = {
            "version": BINDING_VERSION,
            "schema_version": ASSET_SCHEMA_VERSION,
            "framework_version": __version__,
            "source_feature": str(feature_path.resolve()),
            "bindings": bindings,
        }
        normalized = validate_binding_document(document, binding_path)
        dump_yaml(binding_path, normalized.model_dump(mode="json", exclude_none=True))
        record_generated([binding_path], "scenario_binding", cleanup=False, workspace=config)
        results.append(
            BindingGenerationResult(
                path=binding_path,
                binding_count=len(bindings),
                confirmed_count=sum(item["binding_status"] == "confirmed" for item in bindings),
                blocked_count=sum(item["binding_status"] == "blocked" for item in bindings),
            )
        )
    return results


def _build_binding(
    scenario: ScenarioSummary,
    operations: list[OpenApiOperation],
    operation_keys: dict[tuple[str, str, str, str], str],
    existing: ScenarioBinding | None,
    workspace: WorkspaceConfig,
) -> dict[str, Any]:
    classification = classify_scenario(scenario, workspace=workspace)
    matches = (
        match_scenario_to_operations(scenario, operations, workspace=workspace)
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
        "review": {"confirmed_by": "", "confirmed_at": None, "notes": ""},
        "unresolved": unresolved,
    }
    binding["binding_fingerprint"] = _binding_fingerprint(binding)

    if existing and existing.binding_status.value == "confirmed":
        fingerprint_matches = existing.binding_fingerprint == binding["binding_fingerprint"]
        if fingerprint_matches:
            binding["binding_status"] = "confirmed"
            binding["operations"] = [item.model_dump(mode="json") for item in existing.operations]
            binding["examples"] = existing.examples
            binding["review"] = existing.review.model_dump(mode="json")
            binding["unresolved"] = existing.unresolved
        else:
            binding["unresolved"].append("设计场景、接口候选或审核信息已变化，旧 confirmed Binding 必须重新评审")
    return binding


def _candidate(
    operation: OpenApiOperation,
    confidence: str,
    reason: str,
    operation_keys: dict[tuple[str, str, str, str], str],
) -> dict[str, Any]:
    key = operation_keys[operation_identity(operation)]
    return {
        "source_id": operation.source_id,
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


def _discover_features(inputs: Path | Iterable[Path]) -> list[tuple[Path, Path]]:
    values = [inputs] if isinstance(inputs, Path) else list(inputs)
    records: list[tuple[Path, Path]] = []
    seen_outputs: dict[Path, Path] = {}
    for value in values:
        path = Path(value)
        if path.is_file() and path.suffix == ".feature":
            candidates = [(path, Path(path.name))]
        elif path.is_dir():
            candidates = [(item, item.relative_to(path)) for item in sorted(path.rglob("*.feature"))]
        else:
            candidates = []
        for feature_path, relative in candidates:
            output = relative.with_suffix(".bindings.yaml")
            previous = seen_outputs.get(output)
            if previous and previous != feature_path:
                raise ValueError(f"设计 Feature 输出路径冲突：{previous} 与 {feature_path} -> {output}")
            seen_outputs[output] = feature_path
            records.append((feature_path, relative))
    return sorted(records, key=lambda item: str(item[0]))


def _validate_global_scenario_ids(parsed: list[tuple[Path, Path, list[ScenarioSummary]]]) -> None:
    locations: dict[str, list[str]] = {}
    for feature_path, _, scenarios in parsed:
        for scenario in scenarios:
            if scenario.scenario_id:
                locations.setdefault(scenario.scenario_id, []).append(f"{feature_path}:{scenario.scenario_name}")
    duplicates = {key: values for key, values in locations.items() if len(values) > 1}
    if duplicates:
        details = [f"{key}: {', '.join(values)}" for key, values in sorted(duplicates.items())]
        raise ValueError("Scenario ID 必须在全部设计输入中唯一：\n- " + "\n- ".join(details))


def _validate_design_protocol(parsed: list[tuple[Path, Path, list[ScenarioSummary]]]) -> None:
    issues: list[str] = []
    pattern = re.compile(r"^@SCN-[A-Za-z0-9_.-]+$", re.IGNORECASE)
    for feature_path, _, scenarios in parsed:
        for scenario in scenarios:
            ids = [tag for tag in scenario.tags if pattern.fullmatch(tag)]
            location = f"{feature_path}:{scenario.scenario_name}"
            if len(ids) != 1:
                issues.append(f"{location} 必须且只能包含一个 @SCN-* tag，当前 {ids}")
            if not scenario.requirement_ids:
                issues.append(f"{location} 必须至少包含一个 @REQ-* tag")
    if issues:
        raise ValueError("设计态 Gherkin 协议校验失败：\n- " + "\n- ".join(issues))


def _binding_fingerprint(binding: dict[str, Any]) -> str:
    payload = {
        "requirement": binding.get("requirement"),
        "scenario": binding.get("scenario"),
        "automation_scope": binding.get("automation_scope"),
        "operation_candidates": binding.get("operation_candidates"),
        "examples": binding.get("examples"),
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
