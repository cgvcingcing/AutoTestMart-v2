"""Generate and validate reviewable mappings from scenarios to API operations."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

from pydantic import ValidationError

from bdd_framework import __version__
from bdd_framework.assertion_classifier import (
    API_INDIRECT_SCOPE,
    API_SCOPE,
    E2E_PENDING_SCOPE,
    UNRESOLVED_SCOPE,
    classify_scenario,
)
from bdd_framework.domain import ASSET_SCHEMA_VERSION, BindingDocument
from bdd_framework.generation_manifest import record_generated
from bdd_framework.openapi_index import OpenApiOperation, build_operation_index, operations_by_id
from bdd_framework.openapi_naming import build_operation_key_map, operation_identity
from bdd_framework.scenario_parser import ScenarioSummary, parse_feature_file
from bdd_framework.trace_matrix import match_scenario_to_operations
from bdd_framework.yaml_utils import dump_yaml, load_yaml


BINDING_VERSION = ASSET_SCHEMA_VERSION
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
) -> list[BindingGenerationResult]:
    """Generate v2 bindings from external design inputs with project-wide ID checks."""
    operations = build_operation_index() if operations is None else operations
    operation_keys = build_operation_key_map(operations)
    results: list[BindingGenerationResult] = []
    feature_records = _discover_features(design_feature_inputs)
    if not feature_records:
        return results

    parsed = [(feature_path, relative, parse_feature_file(feature_path)) for feature_path, relative in feature_records]
    _validate_global_scenario_ids(parsed)

    for feature_path, relative, scenarios in parsed:
        binding_path = binding_dir / relative.with_suffix(".bindings.yaml")
        existing = _existing_bindings(binding_path, operations)
        bindings = [
            _build_binding(scenario, operations, operation_keys, existing.get(scenario.scenario_id))
            for scenario in scenarios
        ]
        document = {
            "version": BINDING_VERSION,
            "schema_version": ASSET_SCHEMA_VERSION,
            "framework_version": __version__,
            "source_feature": str(feature_path.resolve()),
            "bindings": bindings,
        }
        normalized = validate_binding_document(document, binding_path, operations)
        dump_yaml(binding_path, normalized)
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
    """Load, migrate, and strictly validate every Binding document."""
    documents: list[tuple[Path, dict[str, Any]]] = []
    if not binding_dir.exists():
        return documents
    operations = build_operation_index()
    for path in sorted(binding_dir.rglob("*.bindings.yaml")):
        document = load_yaml(path)
        documents.append((path, validate_binding_document(document, path, operations)))
    return documents


def validate_binding_document(
    document: Any,
    path: Path | None = None,
    operations: list[OpenApiOperation] | None = None,
) -> dict[str, Any]:
    """Migrate v1 assets and validate the complete v2 Binding contract."""
    source = str(path) if path else "binding document"
    if not isinstance(document, dict):
        raise ValueError(f"{source}: Binding 文档必须为对象")
    migrated = _migrate_binding_document(document, operations or [])
    try:
        model = BindingDocument.model_validate(migrated)
    except ValidationError as exc:
        details = []
        for error in exc.errors(include_url=False):
            location = ".".join(str(item) for item in error["loc"]) or "<root>"
            details.append(f"{location}: {error['msg']}")
        raise ValueError(f"{source}: Binding 校验失败\n- " + "\n- ".join(details)) from exc
    return model.model_dump(mode="json", exclude_none=True)


def _build_binding(
    scenario: ScenarioSummary,
    operations: list[OpenApiOperation],
    operation_keys: dict[tuple[str, str, str, str], str],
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
        "review": {"confirmed_by": "", "confirmed_at": None, "notes": ""},
        "unresolved": unresolved,
    }
    binding["binding_fingerprint"] = _binding_fingerprint(binding)

    if existing and existing.get("binding_status") == "confirmed":
        fingerprint_matches = existing.get("binding_fingerprint") == binding["binding_fingerprint"]
        if fingerprint_matches:
            binding["binding_status"] = "confirmed"
            binding["operations"] = existing.get("operations", [])
            binding["examples"] = existing.get("examples", scenario.examples)
            binding["review"] = existing.get("review", {})
            binding["unresolved"] = existing.get("unresolved", [])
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


def _migrate_binding_document(
    document: dict[str, Any],
    operations: list[OpenApiOperation],
) -> dict[str, Any]:
    migrated = dict(document)
    migrated["version"] = BINDING_VERSION
    migrated["schema_version"] = ASSET_SCHEMA_VERSION
    migrated.setdefault("framework_version", __version__)
    migrated.setdefault("source_feature", "legacy.feature")
    bindings: list[dict[str, Any]] = []
    for raw_binding in migrated.get("bindings", []) or []:
        binding = dict(raw_binding)
        scenario = dict(binding.get("scenario", {}) or {})
        scenario_id = str(scenario.get("scenario_id", ""))
        scenario.setdefault("name", scenario_id or "legacy scenario")
        scenario.setdefault("source_file", str(migrated["source_feature"]))
        scenario.setdefault("feature_name", Path(str(migrated["source_feature"])).stem)
        binding["scenario"] = scenario
        binding.setdefault("automation_scope", "api" if binding.get("operations") else "unresolved")
        candidates = [_migrate_candidate(dict(item), operations) for item in binding.get("operation_candidates", []) or []]
        binding["operation_candidates"] = candidates
        migrated_operations = []
        for index, raw_operation in enumerate(binding.get("operations", []) or [], start=1):
            item = dict(raw_operation)
            item.setdefault("sequence", index)
            inferred = _infer_operation(item, candidates, operations)
            item.setdefault("source_id", inferred.source_id if inferred else "")
            item.setdefault("operation_id", inferred.operation_id if inferred else "")
            item.setdefault("method", inferred.method if inferred else "")
            item.setdefault("path", inferred.path if inferred else "")
            item.pop("openapi_file", None)
            migrated_operations.append(item)
        binding["operations"] = migrated_operations
        review = dict(binding.get("review", {}) or {})
        if not review.get("confirmed_at"):
            review["confirmed_at"] = None
        binding["review"] = review
        bindings.append(binding)
    migrated["bindings"] = bindings
    return migrated


def _migrate_candidate(item: dict[str, Any], operations: list[OpenApiOperation]) -> dict[str, Any]:
    if not item.get("source_id"):
        inferred = _infer_operation(item, [], operations)
        if inferred:
            item["source_id"] = inferred.source_id
            item.setdefault("method", inferred.method)
            item.setdefault("path", inferred.path)
            item.setdefault("openapi_file", inferred.openapi_file)
    return item


def _infer_operation(
    value: dict[str, Any],
    candidates: list[dict[str, Any]],
    operations: list[OpenApiOperation],
) -> OpenApiOperation | None:
    operation_id = str(value.get("operation_id", ""))
    source_id = str(value.get("source_id", "")) or None
    method = str(value.get("method", "")).upper()
    path = str(value.get("path", ""))
    possible = operations_by_id(operations, operation_id, source_id) if operation_id else []
    if method:
        possible = [item for item in possible if item.method == method]
    if path:
        possible = [item for item in possible if item.path == path]
    if len(possible) == 1:
        return possible[0]

    case_id = str(value.get("case_id", ""))
    candidate_matches = [
        item
        for item in candidates
        if (operation_id and item.get("operation_id") == operation_id)
        or (case_id and item.get("suggested_case_id") == case_id)
    ]
    if len(candidate_matches) == 1:
        candidate = candidate_matches[0]
        possible = operations_by_id(
            operations,
            str(candidate.get("operation_id", "")),
            str(candidate.get("source_id", "")) or None,
        )
        if len(possible) == 1:
            return possible[0]
    return None


def _initial_status(scope: str, candidates: list[dict[str, Any]]) -> str:
    if scope == E2E_PENDING_SCOPE:
        return "not_applicable"
    if scope == UNRESOLVED_SCOPE:
        return "blocked"
    return "candidate" if candidates else "blocked"


def _existing_bindings(path: Path, operations: list[OpenApiOperation]) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    document = validate_binding_document(load_yaml(path), path, operations)
    return {
        item.get("scenario", {}).get("scenario_id", ""): item
        for item in document.get("bindings", [])
        if item.get("scenario", {}).get("scenario_id")
    }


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
