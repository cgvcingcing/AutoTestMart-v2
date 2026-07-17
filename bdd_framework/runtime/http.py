"""Execute validated API cases through a configured requests session."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
from time import perf_counter
from typing import Any
from urllib.parse import quote

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from bdd_framework.config.redaction import redact_data
from bdd_framework.config.workspace import WorkspaceConfig, ensure_within, load_workspace_config
from bdd_framework.runtime.cases import RuntimeAssetSnapshot
from bdd_framework.domain import OpenApiOperationIdentity
from bdd_framework.runtime.templates import render_value


@dataclass
class ApiExecutionResult:
    case_id: str
    dataset_id: str | None
    operation_sequence: int
    operation: OpenApiOperationIdentity
    status_code: int
    response_body: Any
    response_headers: dict[str, str]
    response_media_type: str
    request: dict[str, Any]
    timings_ms: dict[str, float] = field(default_factory=dict)
    source: str = "http"
    raw_response: requests.Response | None = field(default=None, repr=False)

    def as_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "dataset_id": self.dataset_id,
            "operation_sequence": self.operation_sequence,
            "operation": self.operation.model_dump(mode="python"),
            "status_code": self.status_code,
            "response_body": self.response_body,
            "response_headers": self.response_headers,
            "response_media_type": self.response_media_type,
            "request": self.request,
            "timings_ms": self.timings_ms,
            "source": self.source,
        }


class ApiExecutionError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        case_id: str,
        dataset_id: str | None,
        operation_sequence: int,
        stage: str,
        request: dict[str, Any] | None = None,
        operation: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.case_id = case_id
        self.dataset_id = dataset_id
        self.operation_sequence = operation_sequence
        self.stage = stage
        self.request = request or {}
        self.operation = operation or {}


class ApiCaseRunner:
    """Run one case using connection pooling, Retry, TLS, proxy, and timeout policy."""

    def __init__(
        self,
        runtime_params: dict[str, Any] | None = None,
        session: requests.Session | None = None,
        workspace: WorkspaceConfig | None = None,
        assets: RuntimeAssetSnapshot | None = None,
    ):
        self.workspace = workspace or load_workspace_config()
        self.runtime_params = runtime_params or {}
        self.transport = self.workspace.transport()
        self._owns_session = session is None
        self._closed = False
        self.session = session if session is not None else _build_session(self.transport)
        self._assets = assets

    def set_runtime_params(self, runtime_params: dict[str, Any]) -> None:
        """Replace scenario-local parameters without rebuilding run-scoped resources."""
        self.runtime_params = runtime_params

    def _runtime_assets(self) -> RuntimeAssetSnapshot:
        if self._assets is None:
            self._assets = RuntimeAssetSnapshot.load(self.workspace)
        return self._assets

    def close(self) -> None:
        """Close the session when this runner created it."""
        if self._owns_session and not self._closed:
            self.session.close()
            self._closed = True

    def run(self, case_id: str, dataset_id: str | None, operation_sequence: int) -> ApiExecutionResult:
        operation: dict[str, Any] = {}
        total_started = perf_counter()
        timings: dict[str, float] = {}
        stage_started = perf_counter()
        try:
            case = self._runtime_assets().case(case_id)
            operation = dict(case["openapi"])
            identity = OpenApiOperationIdentity.model_validate(operation)
        except Exception as exc:
            raise ApiExecutionError(
                f"加载接口用例失败：{redact_data(exc, workspace=self.workspace)}",
                case_id=case_id, dataset_id=dataset_id,
                operation_sequence=operation_sequence, stage="case_load", operation=operation,
            ) from None
        timings["case_load"] = _elapsed_ms(stage_started)
        stage_started = perf_counter()
        try:
            dataset = self._runtime_assets().dataset_for_case(dataset_id, case)
        except Exception as exc:
            raise ApiExecutionError(
                f"加载接口数据集失败：{redact_data(exc, workspace=self.workspace)}",
                case_id=case_id, dataset_id=dataset_id,
                operation_sequence=operation_sequence, stage="dataset_load", operation=operation,
            ) from None
        timings["dataset_load"] = _elapsed_ms(stage_started)

        env = self.workspace.environment()
        dataset_variables = {**env, **dataset, **self.runtime_params}
        try:
            stage_started = perf_counter()
            rendered_dataset = render_value(dataset, dataset_variables)
            variables = {**env, **rendered_dataset, **self.runtime_params}
            request_config = render_value(case["request"], variables)
            request_config = _prepare_request_config(
                request_config,
                env,
                variables,
                file_roots=(self.workspace.input_root,),
            )
            if not str(request_config.get("method", "")).strip():
                raise ValueError("request.method 必填")
        except Exception as exc:
            raise ApiExecutionError(
                f"构造接口请求失败：{redact_data(exc, workspace=self.workspace)}",
                case_id=case_id, dataset_id=dataset_id,
                operation_sequence=operation_sequence, stage="request_prepare", operation=operation,
            ) from None
        timings["request_prepare"] = _elapsed_ms(stage_started)
        try:
            stage_started = perf_counter()
            response = self.session.request(**_request_arguments(request_config, self.transport))
        except Exception as exc:
            raise ApiExecutionError(
                f"接口请求失败：{redact_data(exc, workspace=self.workspace)}",
                case_id=case_id, dataset_id=dataset_id,
                operation_sequence=operation_sequence, stage="http_request", request=request_config,
                operation=operation,
            ) from None
        timings["http_request"] = _elapsed_ms(stage_started)

        stage_started = perf_counter()
        media_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if media_type == "application/json" or (media_type.startswith("application/") and media_type.endswith("+json")):
            try:
                body: Any = response.json()
            except ValueError:
                body = response.text
        elif media_type.startswith("text/") or not media_type:
            body = response.text
        else:
            body = response.content
        timings["response_parse"] = _elapsed_ms(stage_started)
        timings["total"] = _elapsed_ms(total_started)
        return ApiExecutionResult(
            case_id=case_id, dataset_id=dataset_id, operation_sequence=operation_sequence,
            operation=identity, status_code=response.status_code, response_body=body,
            response_headers=dict(response.headers), response_media_type=media_type,
            request=request_config, timings_ms=timings, raw_response=response,
        )


def _build_session(config: dict[str, Any]) -> requests.Session:
    retry_config = config.get("retry", {}) or {}
    retry = Retry(
        total=int(retry_config.get("total", 0)),
        backoff_factor=float(retry_config.get("backoff_factor", 0)),
        status_forcelist=tuple(retry_config.get("statuses", []) or []),
        allowed_methods=frozenset(retry_config.get("allowed_methods", []) or []),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(
        max_retries=retry,
        pool_connections=int(config.get("pool_connections", 10)),
        pool_maxsize=int(config.get("pool_maxsize", 20)),
    )
    session = requests.Session()
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    session.trust_env = bool(config.get("trust_env", False))
    proxy = config.get("proxy")
    if proxy:
        session.proxies.update({"http": proxy, "https": proxy})
    return session


def _elapsed_ms(started: float) -> float:
    return round((perf_counter() - started) * 1000, 3)


def _request_arguments(request_config: dict[str, Any], transport: dict[str, Any]) -> dict[str, Any]:
    allowed = {"method", "url", "headers", "params", "data", "json", "files", "cookies", "auth"}
    arguments = {key: value for key, value in request_config.items() if key in allowed}
    arguments["method"] = str(arguments["method"]).upper()
    arguments["timeout"] = (
        float(transport.get("connect_timeout_seconds", 5)),
        float(transport.get("read_timeout_seconds", 15)),
    )
    tls = transport.get("tls", {}) or {}
    arguments["verify"] = tls.get("ca_bundle") or bool(tls.get("verify", False))
    cert = tls.get("client_cert")
    if cert:
        arguments["cert"] = (cert, tls["client_key"]) if tls.get("client_key") else cert
    return arguments


def _prepare_request_config(
    request_config: dict[str, Any],
    env: dict[str, Any],
    variables: dict[str, Any],
    *,
    file_roots: tuple[Path, ...] = (),
) -> dict[str, Any]:
    prepared = dict(request_config)
    prepared["url"] = _replace_path_params(str(prepared["url"]), prepared.pop("path_params", {}) or {}, variables)
    headers = {**(env.get("headers", {}) or {}), **(prepared.get("headers", {}) or {})}
    if headers:
        prepared["headers"] = headers
    if prepared.get("files"):
        headers = dict(prepared.get("headers", {}) or {})
        for name in list(headers):
            if name.lower() == "content-type" and str(headers[name]).lower().startswith("multipart/form-data"):
                headers.pop(name)
        if headers:
            prepared["headers"] = headers
        else:
            prepared.pop("headers", None)
        prepared["files"] = {
            name: _prepare_file_value(value, allowed_roots=file_roots)
            for name, value in prepared["files"].items()
        }
    return prepared


def _prepare_file_value(value: Any, *, allowed_roots: tuple[Path, ...] = ()) -> Any:
    if not isinstance(value, dict):
        return value
    path_value = value.get("path")
    if path_value is not None:
        if not allowed_roots:
            raise ValueError("multipart file paths require an explicit allowed root")
        path = Path(str(path_value)).expanduser()
        if not path.is_absolute():
            raise ValueError("multipart file path must be absolute")
        path = ensure_within(path, allowed_roots)
        if not path.is_file():
            raise ValueError(f"multipart file does not exist: {path}")
        filename = str(value.get("filename") or path.name)
        content = path.read_bytes()
    else:
        filename = str(value.get("filename", "upload.bin"))
        content = value.get("content", "")
    content_type = value.get("content_type")
    return (filename, content, content_type) if content_type else (filename, content)


def _replace_path_params(url: str, path_params: dict[str, Any], variables: dict[str, Any]) -> str:
    values = {**variables, **path_params}
    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in values:
            raise KeyError(f"URL 路径参数缺少取值：{name}")
        return quote(str(values[name]), safe="")
    return re.sub(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", replace, url)
