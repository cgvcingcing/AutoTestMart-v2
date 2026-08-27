"""Pydantic source-of-truth models for the external workspace configuration."""

from __future__ import annotations

import re
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator


PathList = str | list[str]


class ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class WorkspaceRoots(ConfigModel):
    root: str = Field(min_length=1)
    project_name: str = Field(min_length=1)
    requirement_name: str = Field(min_length=1)


class InputConfig(ConfigModel):
    openapi: PathList
    raw_requirements: PathList | None = None
    normalized_prd: PathList | None = None
    bdd_design: PathList | None = None
    database_queries: PathList | None = None
    generated_data: PathList | None = None


class OutputConfig(ConfigModel):
    clarification: str = Field(default="clarification", min_length=1)
    normalized_prd: str = Field(default="normalized-prd", min_length=1)
    bdd_design_scaffold: str = Field(default="bdd-design-scaffold", min_length=1)
    bindings: str = Field(default="bindings", min_length=1)
    executable_features: str = Field(default="executable-features", min_length=1)
    cases: str = Field(default="cases", min_length=1)
    datasets: str = Field(default="datasets", min_length=1)
    quality_reports: str = Field(default="quality-coverage", min_length=1)
    allure_results: str = Field(default="allure-results", min_length=1)
    allure_report: str = Field(default="allure-report", min_length=1)
    orchestration: str = Field(default="orchestration", min_length=1)


class EnvironmentConfig(ConfigModel):
    name: str = Field(min_length=1)
    kind: Literal["test", "release"]
    base_url: str = Field(min_length=1)
    headers: dict[str, str] = Field(default_factory=dict)
    variables: dict[str, Any] = Field(default_factory=dict)

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("base_url 必须是完整的 http/https URI")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("base_url 不得包含 userinfo 凭据；认证信息必须通过外置 header 注入")
        if parsed.query or parsed.fragment:
            raise ValueError("base_url 不得包含 query 或 fragment；动态参数必须由 Case/Dataset 注入")
        return value.rstrip("/")


class RetryConfig(ConfigModel):
    total: int = Field(default=2, ge=0, le=10)
    backoff_factor: float = Field(default=0.5, ge=0)
    allowed_methods: list[str] = Field(
        default_factory=lambda: ["GET", "HEAD", "OPTIONS", "TRACE"]
    )
    statuses: list[int] = Field(default_factory=lambda: [429, 502, 503, 504])

    @field_validator("allowed_methods")
    @classmethod
    def normalize_methods(cls, value: list[str]) -> list[str]:
        return [item.upper() for item in value]


class TlsConfig(ConfigModel):
    verify: bool = False
    ca_bundle: str | None = None
    client_cert: str | None = None
    client_key: str | None = None


class TransportConfig(ConfigModel):
    connect_timeout_seconds: float = Field(default=5.0, gt=0)
    read_timeout_seconds: float = Field(default=15.0, gt=0)
    pool_connections: int = Field(default=10, gt=0)
    pool_maxsize: int = Field(default=20, gt=0)
    retry: RetryConfig = Field(default_factory=RetryConfig)
    tls: TlsConfig = Field(default_factory=TlsConfig)
    proxy: str | None = None
    trust_env: bool = False


DEFAULT_SENSITIVE_KEYS = [
    "authorization",
    "proxy-authorization",
    "cookie",
    "set-cookie",
    "x-api-key",
    "api-key",
    "apikey",
    "access-token",
    "access_token",
    "refresh-token",
    "refresh_token",
    "token",
    "password",
    "passwd",
    "secret",
    "client-secret",
    "client_secret",
    "session",
    "sessionid",
    "session_id",
]


class RedactionConfig(ConfigModel):
    keys: list[str] = Field(default_factory=lambda: list(DEFAULT_SENSITIVE_KEYS))
    query_parameters: list[str] = Field(default_factory=lambda: ["access_token", "api_key", "token"])
    mask: str = "***REDACTED***"
    max_text_length: int = Field(default=20000, ge=256)
    include_response_body: bool = True
    max_response_body_bytes: int = Field(default=1_000_000, ge=1024, le=50_000_000)


class SecurityConfig(ConfigModel):
    redaction: RedactionConfig = Field(default_factory=RedactionConfig)


class OpenApiCompatibilityConfig(ConfigModel):
    spring_generated: Literal["enabled", "disabled"] = "disabled"
    java_generator_placeholders: bool = False
    nullable_properties: list[str] = Field(default_factory=list)


class ConfidenceConfig(ConfigModel):
    high: float = Field(default=0.75, ge=0, le=1)
    medium: float = Field(default=0.45, ge=0, le=1)

    @model_validator(mode="after")
    def validate_order(self) -> "ConfidenceConfig":
        if self.high < self.medium:
            raise ValueError("confidence.high 必须大于等于 medium")
        return self


class MatchingWeights(ConfigModel):
    text: float = Field(default=1.0, ge=0)
    keyword: float = Field(default=0.15, ge=0)
    tag: float = Field(default=0.1, ge=0)
    operation_id: float = Field(default=0.4, ge=0)


class MatchingDictionary(ConfigModel):
    term: str = Field(min_length=1)
    aliases: list[str] = Field(min_length=1)


class MatchingConfig(ConfigModel):
    candidate_limit: int = Field(default=3, ge=1, le=20)
    minimum_score: float = Field(default=0.18, ge=0)
    confidence: ConfidenceConfig = Field(default_factory=ConfidenceConfig)
    weights: MatchingWeights = Field(default_factory=MatchingWeights)
    dictionaries: list[MatchingDictionary] = Field(default_factory=list)


class ClassificationConfig(ConfigModel):
    ui_tags: list[str] = Field(default_factory=lambda: ["ui", "frontend", "e2e", "web", "mobile"])
    ui_keywords: list[str] = Field(
        default_factory=lambda: ["前端", "页面", "展示", "按钮", "卡片", "布局", "文案", "ui", "浏览器", "点击", "打开"]
    )
    api_keywords: list[str] = Field(
        default_factory=lambda: ["接口", "响应", "返回", "状态码", "字段", "jsonpath", "schema", "http", "operationid"]
    )


class AiProviderConfig(ConfigModel):
    provider: Literal["template", "litellm"] = "template"
    model: str | None = None
    api_key_env: str | None = None
    api_base: str | None = None
    timeout_seconds: float = Field(default=60, gt=0)

    @model_validator(mode="after")
    def validate_provider(self) -> "AiProviderConfig":
        if self.provider == "litellm" and not self.model:
            raise ValueError("ai.provider=litellm 时必须配置 model")
        return self


class GenerationPolicy(ConfigModel):
    positive_status: int | None = None
    negative_status_by_reason: dict[str, int] = Field(default_factory=dict)


class OrchestrationConfig(ConfigModel):
    max_failure_iterations: int = Field(default=2, ge=0, le=10)


DataSourceType = Literal[
    "yaml",
    "yaml_dir",
    "json",
    "json_dir",
    "json_sql_export",
    "csv",
    "csv_dir",
    "excel",
    "excel_dir",
    "sql_query",
]


class DataSourceConfig(ConfigModel):
    name: str = Field(min_length=1)
    type: DataSourceType
    path: str | None = Field(default=None, min_length=1)
    query_id: str | None = Field(default=None, min_length=1)
    parameters: dict[str, Any] = Field(default_factory=dict)
    table: str | None = None
    encoding: str | None = None
    delimiter: str | None = None
    sheet: str | None = None

    @model_validator(mode="after")
    def validate_options(self) -> "DataSourceConfig":
        if self.type == "sql_query":
            if not self.query_id:
                raise ValueError("sql_query 数据源必须配置 query_id")
            if self.path or any((self.encoding, self.delimiter, self.sheet)):
                raise ValueError("sql_query 不支持 path/encoding/delimiter/sheet")
            return self
        if not self.path:
            raise ValueError(f"{self.type} 数据源必须配置 path")
        if self.query_id or self.parameters:
            raise ValueError(f"{self.type} 不支持 query_id/parameters")
        if self.type in {"yaml", "yaml_dir", "json", "json_dir"}:
            forbidden = [name for name in ("table", "encoding", "delimiter", "sheet") if getattr(self, name)]
            if forbidden:
                raise ValueError(f"{self.type} 不支持字段：{', '.join(forbidden)}")
        if self.type == "json_sql_export" and any((self.encoding, self.delimiter, self.sheet)):
            raise ValueError("json_sql_export 不支持 encoding/delimiter/sheet")
        if self.type in {"csv", "csv_dir"} and self.sheet:
            raise ValueError("CSV 数据源不支持 sheet")
        if self.type in {"excel", "excel_dir"} and any((self.encoding, self.delimiter)):
            raise ValueError("Excel 数据源不支持 encoding/delimiter")
        return self


DatabasePermission = Literal["select", "insert", "update", "delete"]


class DatabaseAccessConfig(ConfigModel):
    tables: list[str] = Field(min_length=1)
    permissions: list[DatabasePermission] = Field(min_length=1)

    @field_validator("tables")
    @classmethod
    def normalize_tables(cls, value: list[str]) -> list[str]:
        normalized = [item.strip().lower() for item in value if item.strip()]
        if not normalized:
            raise ValueError("tables 不得为空")
        if "*" in normalized and normalized != ["*"]:
            raise ValueError("tables 使用 * 时不得同时配置其他表")
        for table in normalized:
            if table != "*" and not re.fullmatch(r"[A-Za-z0-9_$-]+", table):
                raise ValueError(f"非法表名：{table}")
        if len(normalized) != len(set(normalized)):
            raise ValueError("tables 不得包含重复项")
        return normalized

    @field_validator("permissions")
    @classmethod
    def unique_permissions(cls, value: list[DatabasePermission]) -> list[DatabasePermission]:
        if len(value) != len(set(value)):
            raise ValueError("permissions 不得包含重复项")
        return value


class DatabaseConfig(ConfigModel):
    url: str = Field(min_length=1)
    username: str = Field(min_length=1)
    password: SecretStr = Field(min_length=1)
    access: dict[str, DatabaseAccessConfig] = Field(min_length=1)
    max_affected_rows: int = Field(default=100, ge=1, le=10000)
    pool_size: int = Field(default=5, ge=1, le=50)
    max_overflow: int = Field(default=2, ge=0, le=50)
    pool_recycle_seconds: int = Field(default=1800, ge=30)
    pool_pre_ping: bool = True
    connect_timeout_seconds: int = Field(default=5, ge=1, le=120)
    read_timeout_seconds: int = Field(default=15, ge=1, le=600)
    max_rows: int = Field(default=1000, ge=1, le=10000)
    evidence_max_rows: int = Field(default=20, ge=0, le=1000)

    @field_validator("url")
    @classmethod
    def validate_instance_url(cls, value: str) -> str:
        normalized = value.strip()
        raw = normalized.removeprefix("jdbc:")
        parsed = urlsplit(raw)
        if parsed.scheme != "mysql" or not parsed.hostname:
            raise ValueError("url 必须是 jdbc:mysql://host:port/ 或 mysql://host:port/")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("url 不得包含账号密码；请使用 username/password")
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            raise ValueError("url 只声明 MySQL 实例；数据库由 access 显式授权")
        try:
            _ = parsed.port
        except ValueError as exc:
            raise ValueError("url 端口无效") from exc
        return normalized

    @field_validator("access")
    @classmethod
    def validate_access(cls, value: dict[str, DatabaseAccessConfig]) -> dict[str, DatabaseAccessConfig]:
        for database in value:
            if not re.fullmatch(r"[A-Za-z0-9_$-]+", database):
                raise ValueError(f"非法数据库名：{database}")
        return value

    @model_validator(mode="after")
    def validate_database_limits(self) -> "DatabaseConfig":
        if self.evidence_max_rows > self.max_rows:
            raise ValueError("evidence_max_rows 不得大于 max_rows")
        return self


class BehaviorConfig(ConfigModel):
    clean_before_run: bool = True
    fail_on_unresolved_binding: bool = True


class WorkspaceConfigModel(ConfigModel):
    version: Literal["2.0"] = "2.0"
    workspace: WorkspaceRoots
    inputs: InputConfig
    outputs: OutputConfig = Field(default_factory=OutputConfig)
    environment: EnvironmentConfig
    transport: TransportConfig = Field(default_factory=TransportConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    openapi_compatibility: OpenApiCompatibilityConfig = Field(
        default_factory=OpenApiCompatibilityConfig
    )
    matching: MatchingConfig = Field(default_factory=MatchingConfig)
    classification: ClassificationConfig = Field(default_factory=ClassificationConfig)
    ai: AiProviderConfig = Field(default_factory=AiProviderConfig)
    orchestration: OrchestrationConfig = Field(default_factory=OrchestrationConfig)
    generation: GenerationPolicy = Field(default_factory=GenerationPolicy)
    databases: dict[str, DatabaseConfig] = Field(default_factory=dict)
    data_sources: list[DataSourceConfig] = Field(default_factory=list)
    dataset_templates: dict[str, Any] = Field(default_factory=dict)
    behavior: BehaviorConfig = Field(default_factory=BehaviorConfig)

    @model_validator(mode="after")
    def validate_database_ownership(self) -> "WorkspaceConfigModel":
        owners: dict[str, str] = {}
        for instance_name, instance in self.databases.items():
            for database_name in instance.access:
                normalized = database_name.lower()
                previous = owners.get(normalized)
                if previous is not None:
                    raise ValueError(
                        f"数据库 {database_name} 同时归属于实例 {previous} 和 {instance_name}"
                    )
                owners[normalized] = instance_name
        return self
