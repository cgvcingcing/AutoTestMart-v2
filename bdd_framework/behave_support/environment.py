"""Behave hooks that persist strict operation-level execution records."""

from datetime import datetime, timezone
import os
from uuid import uuid4

from bdd_framework import __version__
from bdd_framework.config.workspace import load_workspace_config
from bdd_framework.domain import ArtifactNames, ExecutionRecord, ExecutionStatus
from bdd_framework.infrastructure.manifest import record_generated
from bdd_framework.infrastructure.runs import new_run_id, validate_run_id
from bdd_framework.config.redaction import redact_data, redact_response_body
from bdd_framework.infrastructure.yaml import dump_yaml


def before_all(context):
    workspace = load_workspace_config()
    configured_run_id = os.environ.get("AUTOTESTMART_RUN_ID")
    run_id = validate_run_id(configured_run_id) if configured_run_id else new_run_id()
    context.ai_bdd = {
        "workspace": workspace,
        "run_id": run_id,
        "params": {}, "last_response": None, "last_execution": None,
        "last_case_id": None, "last_dataset_id": None,
        "last_database_result": None, "last_database_mutation": None, "database_runtime": None,
        "api_runner": None,
        "openapi_validator": None,
        "trace": [], "executions": [], "execution_errors": [], "database_evidence": [],
        "database_mutation_evidence": [],
    }


def before_scenario(context, scenario):
    runtime_params = _scenario_runtime_params()
    context.ai_bdd.update({
        "params": runtime_params, "last_response": None, "last_execution": None,
        "last_case_id": None, "last_dataset_id": None,
        "last_database_result": None, "last_database_mutation": None,
    })
    scenario_id = _scenario_id(scenario)
    example_index = _example_index(scenario)
    context.scenario_state = {
        "scenario_name": scenario.name, "scenario_id": scenario_id,
        "scenario_instance_id": _scenario_instance_id(scenario_id, example_index),
        "example_index": example_index,
        "params": dict(runtime_params), "steps": [], "database_queries": [], "database_mutations": [],
    }


def after_scenario(context, scenario):
    workspace = context.ai_bdd["workspace"]
    status = _execution_status(getattr(scenario, "status", "unknown"))
    failed_step, failure_message = _failure_details(scenario)
    scenario_id = context.scenario_state.get("scenario_id", "")
    for result in context.scenario_state.get("steps", []):
        operation = result.get("operation")
        if not scenario_id or not operation:
            context.ai_bdd["execution_errors"].append({
                "scenario_id": scenario_id, "case_id": result.get("case_id"),
                "dataset_id": result.get("dataset_id"), "error_stage": result.get("error_stage", "trace"),
                "error_message": result.get("error_message") or "执行记录缺少 scenario_id/operation identity",
            })
            continue
        record = ExecutionRecord(
            scenario_id=scenario_id,
            scenario_instance_id=context.scenario_state["scenario_instance_id"],
            example_index=context.scenario_state.get("example_index"),
            run_id=context.ai_bdd["run_id"],
            operation_sequence=result["operation_sequence"], operation=operation,
            case_id=result["case_id"], dataset_id=result.get("dataset_id"),
            scenario_status=status, http_status_code=result.get("status_code"),
            failed_step=failed_step, failure_message=failure_message,
            request=redact_data(result.get("request", {}), workspace=workspace),
            response_body=redact_response_body(result.get("response_body"), workspace=workspace),
            response_headers=redact_data(result.get("response_headers", {}), workspace=workspace),
            response_media_type=result.get("response_media_type", ""), source=result.get("source", "http"),
            error_stage=result.get("error_stage", ""), error_message=result.get("error_message", ""),
            timings_ms=result.get("timings_ms", {}),
            framework_version=__version__,
        )
        payload = record.model_dump(mode="json")
        if not workspace.model.security.redaction.include_response_body:
            payload.pop("response_body", None)
        context.ai_bdd["executions"].append(payload)


def after_all(context):
    workspace = context.ai_bdd["workspace"]
    run_id = context.ai_bdd["run_id"]
    output = workspace.run_evidence_dir(run_id) / ArtifactNames.EXECUTION_SUMMARY
    runtime = context.ai_bdd.get("database_runtime")
    try:
        dump_yaml(output, {
            "schema_version": "2.0", "framework_version": __version__, "run_id": run_id,
            "project_name": workspace.model.workspace.project_name,
            "requirement_name": workspace.model.workspace.requirement_name,
            "environment": {
                "name": workspace.model.environment.name,
                "kind": workspace.model.environment.kind,
                "base_url": workspace.model.environment.base_url,
            },
            "executions": redact_data(context.ai_bdd.get("executions", []), workspace=workspace),
            "database_evidence": redact_data(
                context.ai_bdd.get("database_evidence", []), workspace=workspace
            ),
            "database_mutation_evidence": redact_data(
                context.ai_bdd.get("database_mutation_evidence", []), workspace=workspace
            ),
            "errors": redact_data(context.ai_bdd.get("execution_errors", []), workspace=workspace),
        })
        record_generated(
            [output],
            "behave_execution_summary",
            cleanup=False,
            workspace=workspace,
        )
    finally:
        _close_resource(context.ai_bdd.get("api_runner"))
        if runtime is not None:
            runtime.close()


def _close_resource(resource):
    if resource is not None:
        close = getattr(resource, "close", None)
        if close is not None:
            close()


def _execution_status(status):
    value = _status_name(status)
    mapping = {"passed": ExecutionStatus.PASSED, "failed": ExecutionStatus.FAILED,
               "skipped": ExecutionStatus.SKIPPED, "untested": ExecutionStatus.NOT_RUN,
               "unknown": ExecutionStatus.BROKEN, "error": ExecutionStatus.BROKEN}
    return mapping.get(value, ExecutionStatus.BROKEN)


def _status_name(status):
    name = getattr(status, "name", None) or str(status).split(".")[-1]
    return name.lower()


def _failure_details(scenario):
    for step in getattr(scenario, "steps", []):
        if _status_name(getattr(step, "status", "")) == "failed":
            exception = getattr(step, "exception", None)
            return step.name, str(exception) if exception else ""
    return "", ""


def _scenario_id(scenario):
    tags = getattr(scenario, "effective_tags", None) or getattr(scenario, "tags", []) or []
    for tag in tags:
        value = str(tag).lstrip("@")
        if value.upper().startswith("SCN-"):
            return value
    return ""


def _example_index(scenario):
    for tag in getattr(scenario, "effective_tags", []) or []:
        value = str(tag).lstrip("@")
        if value.upper().startswith("ATM-EXAMPLE-"):
            suffix = value.rsplit("-", 1)[-1]
            if suffix.isdigit() and int(suffix) > 0:
                return int(suffix)
    return None


def _scenario_instance_id(scenario_id, example_index):
    return f"{scenario_id}#example-{example_index:03d}" if example_index else scenario_id


def _scenario_runtime_params(now: datetime | None = None) -> dict[str, object]:
    """Create scenario-local framework metadata without embedding business fixtures."""
    current = now or datetime.now(timezone.utc)
    marker = f"autotest-{current:%Y%m%d%H%M%S}-{uuid4().hex[:8]}"
    return {
        "runMarker": marker,
        "runTimestamp": int(current.timestamp() * 1000),
        "runEpochSeconds": int(current.timestamp()),
    }
