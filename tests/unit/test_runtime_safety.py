from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from bdd_framework.behave_support import api_steps, environment
from bdd_framework.behave_support.environment import _scenario_runtime_params
from bdd_framework.redaction import REDACTED, redact_data
from bdd_framework.request_runner import ApiExecutionError
from bdd_framework.template import render_value


def test_strict_template_rendering_rejects_missing_variables():
    with pytest.raises(Exception, match="missing_value"):
        render_value({"value": "{{ missing_value }}"}, {})


def test_scenario_runtime_params_are_isolated():
    context = SimpleNamespace()
    environment.before_all(context)
    context.ai_bdd["params"]["leaked"] = "old"
    context.ai_bdd["last_response"] = {"status_code": 200}
    scenario = SimpleNamespace(name="new scenario", effective_tags=["SCN-NEW-001"])

    environment.before_scenario(context, scenario)

    assert "leaked" not in context.ai_bdd["params"]
    assert context.ai_bdd["params"]["runMarker"].startswith("autotest-")
    assert isinstance(context.ai_bdd["params"]["runTimestamp"], int)
    assert context.ai_bdd["last_response"] is None
    assert context.scenario_state["scenario_id"] == "SCN-NEW-001"


def test_request_preparation_failure_is_recorded_before_reraising(monkeypatch):
    class FailingRunner:
        def __init__(self, runtime_params):
            self.runtime_params = runtime_params

        def run(self, case_id, dataset_id, operation_sequence):
            operation = {
                "source_id": "fixture-source",
                "operation_id": "missingOperation",
                "method": "GET",
                "path": "/missing",
            }
            raise ApiExecutionError(
                "missing template variable",
                case_id=case_id,
                dataset_id=dataset_id,
                operation_sequence=operation_sequence,
                stage="request_prepare",
                operation=operation,
            )

    monkeypatch.setattr(api_steps, "ApiCaseRunner", FailingRunner)
    context = SimpleNamespace(
        ai_bdd={"params": {}},
        scenario_state={"steps": []},
    )

    with pytest.raises(ApiExecutionError):
        api_steps._execute_case(context, "api.missing", "api.missing.positive")

    assert context.scenario_state["steps"] == [
        {
            "case_id": "api.missing",
            "dataset_id": "api.missing.positive",
            "operation_sequence": 1,
            "operation": {
                "source_id": "fixture-source",
                "operation_id": "missingOperation",
                "method": "GET",
                "path": "/missing",
            },
            "status_code": None,
            "request": {},
            "source": "execution_error",
            "error_stage": "request_prepare",
            "error_message": "missing template variable",
        }
    ]


def test_persisted_evidence_redacts_headers_cookies_query_and_nested_secrets():
    evidence = {
        "url": "https://example.test/items?token=abc&visible=yes",
        "headers": {"Authorization": "Bearer secret", "X-Trace": "safe"},
        "cookies": {"sessionid": "cookie-secret"},
        "body": {"password": "p", "nested": {"client_secret": "s"}},
        "files": {"attachment": ("x.txt", "content", "text/plain")},
    }

    redacted = redact_data(evidence)

    assert "abc" not in redacted["url"]
    assert "visible=yes" in redacted["url"]
    assert redacted["headers"]["Authorization"] == REDACTED
    assert redacted["cookies"]["sessionid"] == REDACTED
    assert redacted["body"]["password"] == REDACTED
    assert redacted["body"]["nested"]["client_secret"] == REDACTED
    assert isinstance(redacted["files"]["attachment"], list)
def test_scenario_runtime_params_expose_only_generic_run_metadata():
    now = datetime(2026, 7, 13, 0, 0, tzinfo=timezone.utc)

    values = _scenario_runtime_params(now)

    assert values["runMarker"].startswith("autotest-20260713000000-")
    assert values["runTimestamp"] == 1783900800000
    assert set(values) == {"runMarker", "runTimestamp"}
