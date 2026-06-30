"""Generic behave steps for low-code API automation.

These steps are intentionally generic. AI-generated feature files should reuse
these step patterns instead of creating scenario-specific Python code.
"""

import json

import allure
from behave import then, when

from bdd_framework.assertion import assert_jsonpath_equals, assert_status_code
from bdd_framework.case_loader import find_case
from bdd_framework.extractor import extract_first_non_empty, extract_one
from bdd_framework.request_runner import ApiCaseRunner
from bdd_framework.schema_validator import validate_response_schema
from bdd_framework.yaml_utils import load_yaml


@when('执行接口用例 "{case_id}"')
def step_execute_api_case(context, case_id):
    """Execute an API case by case id."""
    _execute_case(context, case_id=case_id, dataset_id=None)


@when('使用数据集 "{dataset_id}" 执行接口用例 "{case_id}"')
def step_execute_api_case_with_dataset(context, dataset_id, case_id):
    """Execute an API case with a named dataset."""
    _execute_case(context, case_id=case_id, dataset_id=dataset_id)


@then("响应状态码应为 {status_code:d}")
def step_assert_status_code(context, status_code):
    """Assert response status code."""
    response = context.ai_bdd.get("last_response")
    if response is None:
        raise AssertionError("尚未执行接口用例，无法断言状态码")
    assert_status_code(response, status_code)


@then('保存响应字段 "{jsonpath_expr}" 为 "{param_name}"')
def step_save_response_field(context, jsonpath_expr, param_name):
    """Save a response field to runtime params."""
    response = context.ai_bdd.get("last_response")
    if response is None:
        raise AssertionError("尚未执行接口用例，无法提取响应字段")
    value = extract_one(response["response_body"], jsonpath_expr)
    context.ai_bdd["params"][param_name] = value
    context.scenario_state["params"][param_name] = value


@then('保存首个非空响应字段 "{jsonpath_expr}" 为 "{param_name}"，否则提示 "{empty_message}"')
def step_save_first_non_empty_response_field(context, jsonpath_expr, param_name, empty_message):
    """Save the first non-empty response field to runtime params."""
    response = context.ai_bdd.get("last_response")
    if response is None:
        raise AssertionError("尚未执行接口用例，无法提取响应字段")
    value = extract_first_non_empty(response["response_body"], jsonpath_expr, empty_message)
    context.ai_bdd["params"][param_name] = value
    context.scenario_state["params"][param_name] = value


@then('响应字段 "{jsonpath_expr}" 应等于 "{expected_value}"')
def step_assert_response_field_equals(context, jsonpath_expr, expected_value):
    """Assert a response field equals expected value."""
    response = context.ai_bdd.get("last_response")
    if response is None:
        raise AssertionError("尚未执行接口用例，无法断言响应字段")
    assert_jsonpath_equals(response, jsonpath_expr, expected_value)


@then("响应体应符合 OpenAPI schema")
def step_assert_response_schema(context):
    """Assert response body matches OpenAPI schema configured in the case."""
    response = context.ai_bdd.get("last_response")
    if response is None:
        raise AssertionError("尚未执行接口用例，无法校验响应 schema")
    case, _ = find_case(context.ai_bdd["last_case_id"])
    schema_assert = case.get("schema_assert", {})
    schema = schema_assert.get("response_schema", {})
    openapi_source = case.get("openapi", {}).get("source")
    if not openapi_source:
        raise AssertionError("接口用例缺少 openapi.source，无法解析 schema 引用")
    spec = load_yaml(__import__("pathlib").Path(openapi_source))
    validate_response_schema(response, schema, spec)


def _execute_case(context, case_id, dataset_id):
    runner = ApiCaseRunner(
        runtime_params=context.ai_bdd["params"],
    )
    result = runner.run(case_id=case_id, dataset_id=dataset_id).as_dict()
    context.ai_bdd["last_case_id"] = case_id
    context.ai_bdd["last_dataset_id"] = dataset_id
    context.ai_bdd["last_response"] = result
    context.ai_bdd["trace"].append(
        {
            "feature": context.feature.name,
            "scenario": context.scenario.name,
            "case_id": case_id,
            "dataset_id": dataset_id,
            "status_code": result["status_code"],
            "source": result["source"],
        }
    )
    context.scenario_state["steps"].append(result)
    _attach_execution_evidence(result)


def _attach_execution_evidence(result):
    allure.attach(
        json.dumps(result["request"], ensure_ascii=False, indent=2),
        name=f"{result['case_id']} request",
        attachment_type=allure.attachment_type.JSON,
    )
    allure.attach(
        json.dumps(
            {
                "status_code": result["status_code"],
                "response_body": result["response_body"],
                "source": result["source"],
            },
            ensure_ascii=False,
            indent=2,
        ),
        name=f"{result['case_id']} response",
        attachment_type=allure.attachment_type.JSON,
    )
