"""Generic Behave steps for confirmed API bindings."""

import json

import allure
from behave import then, when

from bdd_framework.assertion import assert_jsonpath_equals, assert_status_code
from bdd_framework.extractor import extract_first_non_empty, extract_one
from bdd_framework.openapi_runtime import validate_execution
from bdd_framework.redaction import redact_data
from bdd_framework.request_runner import ApiCaseRunner, ApiExecutionError


@when('执行接口用例 "{case_id}"，操作序号 {sequence:d}')
def step_execute_api_case(context, case_id, sequence):
    _execute_case(context, case_id, None, sequence)


@when('使用数据集 "{dataset_id}"、操作序号 {sequence:d} 执行接口用例 "{case_id}"')
def step_execute_api_case_with_dataset(context, dataset_id, sequence, case_id):
    _execute_case(context, case_id, dataset_id, sequence)


@when('执行接口用例 "{case_id}"')
def step_execute_legacy_case(context, case_id):
    _execute_case(context, case_id, None, 1)


@when('使用数据集 "{dataset_id}" 执行接口用例 "{case_id}"')
def step_execute_legacy_dataset(context, dataset_id, case_id):
    _execute_case(context, case_id, dataset_id, 1)


@then("响应状态码应为 {status_code:d}")
def step_assert_status_code(context, status_code):
    response = _last_response(context, "断言状态码")
    assert_status_code(response, status_code)


@then('保存响应字段 "{jsonpath_expr}" 为 "{param_name}"')
def step_save_response_field(context, jsonpath_expr, param_name):
    response = _last_response(context, "提取响应字段")
    value = extract_one(response["response_body"], jsonpath_expr)
    context.ai_bdd["params"][param_name] = value
    context.scenario_state["params"][param_name] = value


@then('保存首个非空响应字段 "{jsonpath_expr}" 为 "{param_name}"，否则提示 "{empty_message}"')
def step_save_first_non_empty_response_field(context, jsonpath_expr, param_name, empty_message):
    response = _last_response(context, "提取响应字段")
    value = extract_first_non_empty(response["response_body"], jsonpath_expr, empty_message)
    context.ai_bdd["params"][param_name] = value
    context.scenario_state["params"][param_name] = value


@then('响应字段 "{jsonpath_expr}" 应等于 "{expected_value}"')
def step_assert_response_field_equals(context, jsonpath_expr, expected_value):
    assert_jsonpath_equals(_last_response(context, "断言响应字段"), jsonpath_expr, expected_value)


@then("响应应符合 OpenAPI operation")
def step_assert_openapi_operation(context):
    execution = context.ai_bdd.get("last_execution")
    if execution is None or execution.raw_response is None:
        raise AssertionError("尚未完成 HTTP 执行，无法校验 OpenAPI operation")
    validate_execution(execution.operation, execution.raw_response)


@then("响应体应符合 OpenAPI schema")
def step_assert_legacy_schema(context):
    step_assert_openapi_operation(context)


def _last_response(context, action):
    response = context.ai_bdd.get("last_response")
    if response is None:
        raise AssertionError(f"尚未执行接口用例，无法{action}")
    return response


def _execute_case(context, case_id, dataset_id=None, sequence=1):
    runner = ApiCaseRunner(runtime_params=context.ai_bdd["params"])
    try:
        execution = runner.run(case_id=case_id, dataset_id=dataset_id, operation_sequence=sequence)
        result = execution.as_dict()
    except ApiExecutionError as exc:
        context.scenario_state["steps"].append({
            "case_id": exc.case_id, "dataset_id": exc.dataset_id,
            "operation_sequence": exc.operation_sequence, "operation": exc.operation,
            "status_code": None, "request": exc.request, "source": "execution_error",
            "error_stage": exc.stage, "error_message": str(exc),
        })
        raise
    context.ai_bdd.update({
        "last_case_id": case_id, "last_dataset_id": dataset_id,
        "last_response": result, "last_execution": execution,
    })
    context.ai_bdd["trace"].append({
        "feature": context.feature.name, "scenario": context.scenario.name,
        "case_id": case_id, "dataset_id": dataset_id, "operation_sequence": sequence,
        "operation": result["operation"], "status_code": result["status_code"], "source": result["source"],
    })
    context.scenario_state["steps"].append(result)
    _attach_execution_evidence(result)


def _attach_execution_evidence(result):
    allure.attach(json.dumps(redact_data(result["request"]), ensure_ascii=False, indent=2),
                  name=f"{result['case_id']} request", attachment_type=allure.attachment_type.JSON)
    response = {"status_code": result["status_code"], "headers": result["response_headers"],
                "media_type": result["response_media_type"], "response_body": result["response_body"]}
    allure.attach(json.dumps(redact_data(response), ensure_ascii=False, indent=2),
                  name=f"{result['case_id']} response", attachment_type=allure.attachment_type.JSON)
