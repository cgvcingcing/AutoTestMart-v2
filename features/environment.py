"""Behave runtime hooks for the AI-BDD API automation flow."""

from bdd_framework.artifact_config import output_quality_report_dir
from bdd_framework.generation_manifest import record_generated
from bdd_framework.yaml_utils import dump_yaml


def before_all(context):
    """Initialize shared runtime state for one behave run."""
    context.ai_bdd = {
        "params": {},
        "last_response": None,
        "last_case_id": None,
        "last_dataset_id": None,
        "trace": [],
        "executions": [],
    }


def before_scenario(context, scenario):
    """Initialize scenario-level runtime state."""
    context.scenario_state = {
        "scenario_name": scenario.name,
        "params": {},
        "steps": [],
    }


def after_scenario(context, scenario):
    """Persist final scenario status for coverage reporting."""
    status = _status_name(getattr(scenario, "status", "unknown"))
    failed_step, failure_message = _failure_details(scenario)
    for result in context.scenario_state.get("steps", []):
        context.ai_bdd["executions"].append(
            {
                "feature": context.feature.name,
                "scenario": scenario.name,
                "case_id": result.get("case_id"),
                "dataset_id": result.get("dataset_id"),
                "http_status_code": result.get("status_code"),
                "scenario_status": status,
                "failed_step": failed_step,
                "failure_message": failure_message,
                "request": result.get("request", {}),
                "source": result.get("source"),
            }
        )


def after_all(context):
    """Persist a lightweight execution summary for coverage reporting."""
    output = output_quality_report_dir() / "behave_execution_summary.yaml"
    dump_yaml(
        output,
        {"executions": context.ai_bdd.get("executions", [])},
    )
    record_generated([output], "behave_execution_summary")


def _status_name(status):
    """Return a lowercase behave status name."""
    name = getattr(status, "name", None) or str(status).split(".")[-1]
    return name.lower()


def _failure_details(scenario):
    """Return the first failed step name and error message."""
    for step in getattr(scenario, "steps", []):
        if _status_name(getattr(step, "status", "")) != "failed":
            continue
        exception = getattr(step, "exception", None)
        return step.name, str(exception) if exception else ""
    return "", ""
