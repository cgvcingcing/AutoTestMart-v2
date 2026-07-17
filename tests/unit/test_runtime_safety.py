from __future__ import annotations

from datetime import datetime, timezone
import subprocess
import sys
from types import SimpleNamespace

import pytest
import yaml

from bdd_framework.behave_support import api_steps, environment
from bdd_framework.behave_support.environment import _scenario_runtime_params
from bdd_framework.config.redaction import REDACTED, redact_data, redact_response_body
from bdd_framework.config.models import RedactionConfig
from bdd_framework.runtime.http import ApiExecutionError
from bdd_framework.runtime.templates import render_value
from bdd_framework.runtime import cases as runtime_cases


def test_strict_template_rendering_rejects_missing_variables():
    with pytest.raises(Exception, match="missing_value"):
        render_value({"value": "{{ missing_value }}"}, {})


def test_runtime_template_can_render_relative_epoch_as_utc_iso8601():
    rendered = render_value(
        {"evaluateTime": "{{ (runEpochSeconds + 900) | utc_iso8601 }}"},
        {"runEpochSeconds": 1783900800},
    )

    assert rendered == {"evaluateTime": "2026-07-13T00:15:00Z"}


def test_runtime_template_preserves_numeric_looking_literal_strings():
    rendered = render_value(
        {"itemCode": "SKU-001", "renderedEpoch": "{{ runEpochSeconds + 600 }}"},
        {"runEpochSeconds": 1783900800},
    )

    assert rendered == {"itemCode": "SKU-001", "renderedEpoch": 1783901400}


def test_runtime_template_uses_jinja_native_types_for_expressions():
    rendered = render_value(
        {
            "negative": "{{ -1 }}",
            "decimal": "{{ 1 / 2 }}",
            "mixed": "SKU-{{ item_id }}",
            "literal": "001",
        },
        {"item_id": 7},
    )

    assert rendered == {
        "negative": -1,
        "decimal": 0.5,
        "mixed": "SKU-7",
        "literal": "001",
    }


def test_scenario_runtime_params_are_isolated(workspace_factory):
    workspace_factory()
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


def test_api_runner_is_reused_until_run_finishes(workspace_factory):
    workspace_factory()
    context = SimpleNamespace()
    environment.before_all(context)
    closed = []
    context.ai_bdd["api_runner"] = SimpleNamespace(close=lambda: closed.append(True))
    scenario = SimpleNamespace(
        name="read-only scenario",
        effective_tags=["SCN-READ-001"],
        status="passed",
        steps=[],
    )

    environment.before_scenario(context, scenario)
    environment.after_scenario(context, scenario)

    assert closed == []

    environment.after_all(context)

    assert closed == [True]


def test_request_preparation_failure_is_recorded_before_reraising(monkeypatch):
    class FailingRunner:
        def __init__(self, runtime_params, workspace):
            self.runtime_params = runtime_params
            self.workspace = workspace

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
        ai_bdd={"params": {}, "workspace": object()},
        scenario_state={"steps": []},
    )

    with pytest.raises(ApiExecutionError):
        api_steps._execute_case(context, "api.missing", "api.missing.positive", 1)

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

    redacted = redact_data(evidence, config=RedactionConfig())

    assert "abc" not in redacted["url"]
    assert "visible=yes" in redacted["url"]
    assert redacted["headers"]["Authorization"] == REDACTED
    assert redacted["cookies"]["sessionid"] == REDACTED
    assert redacted["body"]["password"] == REDACTED
    assert redacted["body"]["nested"]["client_secret"] == REDACTED
    assert isinstance(redacted["files"]["attachment"], list)


def test_redaction_masks_camel_case_and_suffix_token_keys():
    redacted = redact_data(
        {
            "overlapConfirmToken": "one",
            "exceptionFileToken": "two",
            "nested": {"authToken": "three", "tokenizedLabel": "visible"},
        },
        config=RedactionConfig(),
    )

    assert redacted["overlapConfirmToken"] == REDACTED
    assert redacted["exceptionFileToken"] == REDACTED
    assert redacted["nested"]["authToken"] == REDACTED
    assert redacted["nested"]["tokenizedLabel"] == "visible"


def test_response_body_policy_can_omit_or_truncate_evidence():
    omitted = redact_response_body(
        {"token": "secret"},
        config=RedactionConfig(include_response_body=False),
    )
    truncated = redact_response_body(
        {"items": ["x" * 1024, "y" * 1024]},
        config=RedactionConfig(max_response_body_bytes=1024),
    )

    assert omitted is None
    assert truncated["_truncated"] is True
    assert truncated["redacted_bytes"] > 1024
    assert len(truncated["redacted_sha256"]) == 64


def test_explicit_assertions_remain_active_under_python_optimized_mode():
    completed = subprocess.run(
        [
            sys.executable,
            "-O",
            "-c",
            (
                "from bdd_framework.runtime.assertions import assert_comparison; "
                "assert_comparison(1, 2, '==', 'optimized assertion');"
            ),
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode != 0
    assert "AssertionError: optimized assertion" in completed.stderr


def test_scenario_runtime_params_expose_only_generic_run_metadata():
    now = datetime(2026, 7, 13, 0, 0, tzinfo=timezone.utc)

    values = _scenario_runtime_params(now)

    assert values["runMarker"].startswith("autotest-20260713000000-")
    assert values["runTimestamp"] == 1783900800000
    assert values["runEpochSeconds"] == 1783900800
    assert set(values) == {"runMarker", "runTimestamp", "runEpochSeconds"}


def test_after_scenario_persists_redacted_binary_request_and_response_body(workspace_factory):
    workspace_factory()
    context = SimpleNamespace()
    environment.before_all(context)
    scenario = SimpleNamespace(
        name="multipart upload",
        effective_tags=["SCN-UPLOAD-001"],
        status="passed",
        steps=[],
    )
    environment.before_scenario(context, scenario)
    context.scenario_state["steps"].append(
        {
            "operation_sequence": 1,
            "operation": {
                "source_id": "fixture-source",
                "operation_id": "uploadFixture",
                "method": "POST",
                "path": "/fixtures",
            },
            "case_id": "api.fixture.upload",
            "dataset_id": "api.fixture.upload.positive",
            "status_code": 200,
            "request": {
                "headers": {"Authorization": "Bearer secret"},
                "files": {"file": ("fixture.xlsx", b"PK\x03\x04\x89", "application/xlsx")},
            },
            "response_body": {"token": "secret", "data": {"id": "1"}},
            "response_headers": {"Content-Type": "application/json"},
            "response_media_type": "application/json",
            "source": "http",
        }
    )

    environment.after_scenario(context, scenario)

    record = context.ai_bdd["executions"][0]
    assert record["request"]["headers"]["Authorization"] == REDACTED
    assert record["request"]["files"]["file"][1] == "<binary:5 bytes>"
    assert record["response_body"]["token"] == REDACTED
    assert record["response_body"]["data"] == {"id": "1"}
    assert record["run_id"].startswith("run-")


def test_after_scenario_omits_response_body_when_disabled(workspace_factory):
    roots = workspace_factory()
    config = yaml.safe_load(roots["config"].read_text(encoding="utf-8"))
    config["security"] = {"redaction": {"include_response_body": False}}
    roots["config"].write_text(
        yaml.safe_dump(config, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    context = SimpleNamespace()
    environment.before_all(context)
    scenario = SimpleNamespace(
        name="body disabled",
        effective_tags=["SCN-BODY-001"],
        status="passed",
        steps=[],
    )
    environment.before_scenario(context, scenario)
    context.scenario_state["steps"].append({
        "operation_sequence": 1,
        "operation": {
            "source_id": "fixture-source",
            "operation_id": "getFixture",
            "method": "GET",
            "path": "/fixtures",
        },
        "case_id": "api.fixture.get",
        "status_code": 200,
        "request": {},
        "response_body": {"token": "secret"},
        "response_headers": {"Set-Cookie": "session=secret"},
    })

    environment.after_scenario(context, scenario)

    record = context.ai_bdd["executions"][0]
    assert "response_body" not in record
    assert record["response_headers"]["Set-Cookie"] == REDACTED


def test_external_dataset_values_cannot_bypass_generated_dataset_ownership(monkeypatch):
    identity = {
        "source_id": "fixture-source",
        "operation_id": "getFixture",
        "method": "GET",
        "path": "/fixtures/{fixtureId}",
    }
    case = {"id": "api.fixture", "openapi": identity}
    generated = {
        "api.fixture.positive": {
            "case_id": "api.fixture",
            "operation": identity,
            "values": {"fixtureId": "generated"},
        }
    }
    monkeypatch.setattr(runtime_cases, "load_datasets", lambda workspace: generated)
    monkeypatch.setattr(
        runtime_cases,
        "load_external_data",
        lambda workspace: {"datasets": {"api.fixture.positive": {"fixtureId": "external"}}},
    )

    assert runtime_cases.get_dataset_for_case("api.fixture.positive", case, object()) == {
        "fixtureId": "external"
    }

    with pytest.raises(runtime_cases.DatasetNotFoundError):
        runtime_cases.get_dataset_for_case("api.fixture.unknown", case, object())
