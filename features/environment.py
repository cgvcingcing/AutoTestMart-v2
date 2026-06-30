"""Behave runtime hooks for the AI-BDD API automation flow."""

from bdd_framework.artifact_config import output_quality_report_dir
from bdd_framework.yaml_utils import dump_yaml


def before_all(context):
    """Initialize shared runtime state for one behave run."""
    context.ai_bdd = {
        "params": {},
        "last_response": None,
        "last_case_id": None,
        "last_dataset_id": None,
        "trace": [],
    }


def before_scenario(context, scenario):
    """Initialize scenario-level runtime state."""
    context.scenario_state = {
        "scenario_name": scenario.name,
        "params": {},
        "steps": [],
    }


def after_all(context):
    """Persist a lightweight execution summary for coverage reporting."""
    dump_yaml(
        output_quality_report_dir() / "behave_execution_summary.yaml",
        {"executions": context.ai_bdd.get("trace", [])},
    )
