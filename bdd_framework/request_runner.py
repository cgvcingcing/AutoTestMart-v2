"""Execute low-code API cases against real HTTP services."""

from dataclasses import dataclass
import re
from typing import Any
from urllib.parse import quote

import requests

from bdd_framework.case_loader import get_case, get_dataset_for_case
from bdd_framework.env_loader import load_env
from bdd_framework.template import render_value


@dataclass
class ApiExecutionResult:
    """Normalized API execution result."""

    case_id: str
    dataset_id: str | None
    status_code: int
    response_body: Any
    request: dict[str, Any]
    source: str

    def as_dict(self) -> dict[str, Any]:
        """Return a serializable result."""
        return {
            "case_id": self.case_id,
            "dataset_id": self.dataset_id,
            "status_code": self.status_code,
            "response_body": self.response_body,
            "request": self.request,
            "source": self.source,
        }


class ApiCaseRunner:
    """Run API cases from YAML definitions."""

    def __init__(self, runtime_params: dict[str, Any] | None = None):
        self.runtime_params = runtime_params or {}

    def run(self, case_id: str, dataset_id: str | None = None) -> ApiExecutionResult:
        """Run one API case with an optional dataset."""
        case = get_case(case_id)
        dataset = get_dataset_for_case(dataset_id, case)
        env = load_env()
        variables = dict(env)
        variables.update(dataset)
        variables.update(self.runtime_params)

        request_config = render_value(case.get("request", {}), variables)
        request_config = _prepare_request_config(request_config, env, variables)
        response = requests.request(
            method=request_config.get("method", "GET"),
            url=request_config["url"],
            headers=request_config.get("headers"),
            params=request_config.get("params"),
            data=request_config.get("data"),
            json=request_config.get("json"),
            cookies=request_config.get("cookies"),
            auth=request_config.get("auth"),
            timeout=request_config.get("timeout", 15),
        )

        try:
            response_body = response.json()
        except ValueError:
            response_body = response.text

        return ApiExecutionResult(
            case_id=case_id,
            dataset_id=dataset_id,
            status_code=response.status_code,
            response_body=response_body,
            request=request_config,
            source="http",
        )


def _prepare_request_config(
    request_config: dict[str, Any],
    env: dict[str, Any],
    variables: dict[str, Any],
) -> dict[str, Any]:
    """Merge env headers and render path parameters before sending."""
    prepared = dict(request_config)
    prepared["url"] = _replace_path_params(
        str(prepared["url"]),
        prepared.pop("path_params", {}) or {},
        variables,
    )

    env_headers = env.get("headers", {}) or {}
    case_headers = prepared.get("headers", {}) or {}
    headers = {**env_headers, **case_headers}
    if headers:
        prepared["headers"] = headers

    return prepared


def _replace_path_params(
    url: str,
    path_params: dict[str, Any],
    variables: dict[str, Any],
) -> str:
    """Replace OpenAPI-style {param} tokens in URLs."""
    values = dict(variables)
    values.update(path_params)

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in values:
            raise KeyError(f"URL 路径参数缺少取值：{name}")
        return quote(str(values[name]), safe="")

    return re.sub(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", replace, url)
