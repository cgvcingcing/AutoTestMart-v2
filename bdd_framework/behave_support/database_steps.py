"""Generic Behave steps for safe named database queries and mutations."""

import json

import allure
from behave import then, when

from bdd_framework.template import render_value


@when('执行数据库命名查询 "{query_id}"')
def step_execute_named_query_without_parameters(context, query_id):
    _execute_named_query(context, query_id, {})


@then('执行数据库命名查询 "{query_id}"，参数为 \'{parameters_json}\'')
def step_execute_named_query(context, query_id, parameters_json):
    _execute_named_query(context, query_id, _parameters(context, parameters_json))


@when('执行数据库命名变更 "{mutation_id}"')
def step_execute_named_mutation_without_parameters(context, mutation_id):
    _execute_named_mutation(context, mutation_id, {})


@when('执行数据库命名变更 "{mutation_id}"，参数为 \'{parameters_json}\'')
def step_execute_named_mutation(context, mutation_id, parameters_json):
    _execute_named_mutation(context, mutation_id, _parameters(context, parameters_json))


@then('数据库变更影响行数应 {operator} {expected:d}')
def step_assert_database_affected_rows(context, operator, expected):
    from bdd_framework.database.assertions import assert_mutation_result

    result = _last_mutation(context, "断言数据库变更影响行数")
    assertion = {"operator": operator, "expected": expected}
    assert_mutation_result(result, assertion)
    _mark_last_mutation_evidence_assertion(context, assertion)


@then('数据库查询行数应 {operator} {expected:d}')
def step_assert_database_row_count(context, operator, expected):
    from bdd_framework.database.assertions import assert_query_result

    result = _last_result(context, "断言数据库查询行数")
    assertion = {"type": "row_count", "operator": operator, "expected": expected}
    assert_query_result(result, assertion)
    _mark_last_evidence_assertion(context, assertion)


@then('数据库查询字段 "{jsonpath_expr}" 应等于 JSON \'{expected_json}\'')
def step_assert_database_jsonpath(context, jsonpath_expr, expected_json):
    from bdd_framework.database.assertions import assert_query_result

    result = _last_result(context, "断言数据库查询字段")
    assertion = {
        "type": "jsonpath_equals",
        "jsonpath": jsonpath_expr,
        "expected": json.loads(expected_json),
    }
    assert_query_result(result, assertion)
    _mark_last_evidence_assertion(context, assertion)


@then(
    '在 {timeout:g} 秒内每 {interval:g} 秒轮询数据库命名查询 "{query_id}"，'
    '参数为 \'{parameters_json}\'，直到行数 {operator} {expected:d}'
)
def step_poll_database_row_count(
    context,
    timeout,
    interval,
    query_id,
    parameters_json,
    operator,
    expected,
):
    assertion = {"type": "row_count", "operator": operator, "expected": expected}
    _poll(context, query_id, _parameters(context, parameters_json), assertion, timeout, interval)


@then(
    '在 {timeout:g} 秒内每 {interval:g} 秒轮询数据库命名查询 "{query_id}"，'
    '参数为 \'{parameters_json}\'，直到字段 "{jsonpath_expr}" 等于 JSON \'{expected_json}\''
)
def step_poll_database_jsonpath(
    context,
    timeout,
    interval,
    query_id,
    parameters_json,
    jsonpath_expr,
    expected_json,
):
    assertion = {
        "type": "jsonpath_equals",
        "jsonpath": jsonpath_expr,
        "expected": json.loads(expected_json),
    }
    _poll(context, query_id, _parameters(context, parameters_json), assertion, timeout, interval)


@then('保存数据库查询字段 "{jsonpath_expr}" 为 "{param_name}"')
def step_save_database_field(context, jsonpath_expr, param_name):
    from bdd_framework.database.assertions import extract_query_value

    value = extract_query_value(_last_result(context, "提取数据库查询字段"), jsonpath_expr)
    context.ai_bdd["params"][param_name] = value
    context.scenario_state["params"][param_name] = value


def _execute_named_query(context, query_id, parameters):
    result = _runtime(context).execute(query_id, parameters)
    _store_result(context, result)


def _execute_named_mutation(context, mutation_id, parameters):
    result = _runtime(context).execute_mutation(mutation_id, parameters)
    _store_mutation_result(context, result)


def _poll(context, query_id, parameters, assertion, timeout, interval):
    from bdd_framework.database.assertions import DatabasePollingAssertionError

    try:
        result, attempts = _runtime(context).poll(
            query_id,
            parameters,
            assertion,
            float(timeout),
            float(interval),
        )
    except DatabasePollingAssertionError as exc:
        _store_result(context, exc.result, assertion=assertion, attempts=exc.attempts)
        raise
    _store_result(context, result, assertion=assertion, attempts=attempts)


def _runtime(context):
    runtime = context.ai_bdd.get("database_runtime")
    if runtime is None:
        from bdd_framework.database.runtime import DatabaseRuntime

        runtime = DatabaseRuntime.from_active_workspace()
        context.ai_bdd["database_runtime"] = runtime
    return runtime


def _parameters(context, raw):
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AssertionError("数据库命名查询参数必须是 JSON 对象") from exc
    if not isinstance(value, dict):
        raise AssertionError("数据库命名查询参数必须是 JSON 对象")
    return render_value(value, context.ai_bdd["params"])


def _last_result(context, action):
    result = context.ai_bdd.get("last_database_result")
    if result is None:
        raise AssertionError(f"尚未执行数据库命名查询，无法{action}")
    return result


def _last_mutation(context, action):
    result = context.ai_bdd.get("last_database_mutation")
    if result is None:
        raise AssertionError(f"尚未执行数据库命名变更，无法{action}")
    return result


def _store_result(context, result, assertion=None, attempts=1):
    from bdd_framework.database.evidence import build_query_evidence

    runtime = _runtime(context)
    evidence = build_query_evidence(
        result,
        assertion=assertion,
        attempts=attempts,
        evidence_max_rows=runtime.evidence_max_rows(result.database),
    )
    evidence.update({
        "scenario_id": context.scenario_state.get("scenario_id", ""),
        "scenario_name": context.scenario_state.get("scenario_name", ""),
    })
    context.ai_bdd["last_database_result"] = result
    context.ai_bdd["database_evidence"].append(evidence)
    context.scenario_state["database_queries"].append(evidence)
    allure.attach(
        json.dumps(evidence, ensure_ascii=False, indent=2),
        name=f"{result.query_id} database evidence",
        attachment_type=allure.attachment_type.JSON,
    )


def _store_mutation_result(context, result):
    from bdd_framework.database.evidence import build_mutation_evidence

    evidence = build_mutation_evidence(result)
    evidence.update({
        "scenario_id": context.scenario_state.get("scenario_id", ""),
        "scenario_name": context.scenario_state.get("scenario_name", ""),
        "assertion": {},
    })
    context.ai_bdd["last_database_mutation"] = result
    context.ai_bdd["database_mutation_evidence"].append(evidence)
    context.scenario_state["database_mutations"].append(evidence)
    allure.attach(
        json.dumps(evidence, ensure_ascii=False, indent=2),
        name=f"{result.mutation_id} database mutation evidence",
        attachment_type=allure.attachment_type.JSON,
    )


def _mark_last_evidence_assertion(context, assertion):
    if context.ai_bdd.get("database_evidence"):
        context.ai_bdd["database_evidence"][-1]["assertion"] = assertion
    if context.scenario_state.get("database_queries"):
        context.scenario_state["database_queries"][-1]["assertion"] = assertion


def _mark_last_mutation_evidence_assertion(context, assertion):
    if context.ai_bdd.get("database_mutation_evidence"):
        context.ai_bdd["database_mutation_evidence"][-1]["assertion"] = assertion
    if context.scenario_state.get("database_mutations"):
        context.scenario_state["database_mutations"][-1]["assertion"] = assertion
