"""Strict named-query catalog loaded from the external input workspace."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from bdd_framework.config.workspace import ensure_within
from bdd_framework.infrastructure.yaml import load_yaml


ParameterType = Literal[
    "string", "integer", "number", "boolean", "decimal", "date", "datetime", "uuid", "json"
]
StatementKind = Literal["select", "insert", "update", "delete"]
_BIND_PARAMETER = re.compile(r"(?<!:):([A-Za-z_][A-Za-z0-9_]*)")


class QueryCatalogError(ValueError):
    """Raised when query metadata or parameters violate the catalog contract."""


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class QueryParameter(_StrictModel):
    required: bool = True
    type: ParameterType = "string"


class QueryDefinition(_StrictModel):
    database: str = Field(min_length=1)
    sql_path: str = Field(min_length=1)
    kind: StatementKind = "select"
    target_table: str | None = Field(default=None, min_length=1)
    parameters: dict[str, QueryParameter] = Field(default_factory=dict)
    max_rows: int | None = Field(default=None, ge=1, le=10000)
    max_affected_rows: int | None = Field(default=None, ge=1, le=10000)

    @model_validator(mode="after")
    def validate_statement_limits(self) -> "QueryDefinition":
        if self.kind == "select":
            if self.target_table or self.max_affected_rows is not None:
                raise ValueError("SELECT 不支持 target_table/max_affected_rows")
        else:
            if not self.target_table:
                raise ValueError("数据库变更必须声明 target_table")
            if self.max_rows is not None:
                raise ValueError("数据库变更不支持 max_rows")
        return self


class QueryDocument(_StrictModel):
    queries: dict[str, QueryDefinition]

    @model_validator(mode="after")
    def require_queries(self) -> "QueryDocument":
        if not self.queries:
            raise ValueError("queries 不得为空")
        return self


@dataclass(frozen=True)
class NamedQuery:
    query_id: str
    database: str
    sql_path: Path
    sql: str
    parameters: dict[str, QueryParameter]
    kind: StatementKind = "select"
    target_table: str | None = None
    max_rows: int | None = None
    max_affected_rows: int | None = None

    def bind_parameters(self, values: dict[str, Any] | None) -> dict[str, Any]:
        supplied = dict(values or {})
        extras = sorted(set(supplied) - set(self.parameters))
        if extras:
            raise QueryCatalogError(f"命名查询 {self.query_id} 收到未声明参数：{', '.join(extras)}")
        bound: dict[str, Any] = {}
        for name, definition in self.parameters.items():
            if name not in supplied:
                if definition.required:
                    raise QueryCatalogError(f"命名查询 {self.query_id} 缺少必填参数：{name}")
                bound[name] = None
                continue
            bound[name] = _coerce_parameter(self.query_id, name, supplied[name], definition)
        return bound


class QueryCatalog:
    def __init__(self, queries: dict[str, NamedQuery]):
        self._queries = dict(queries)

    @classmethod
    def load(cls, configured_paths: list[Path], input_root: Path) -> "QueryCatalog":
        documents = _discover_documents(configured_paths)
        queries: dict[str, NamedQuery] = {}
        for document_path in documents:
            try:
                raw = load_yaml(document_path)
                document = QueryDocument.model_validate(raw)
            except (ValidationError, TypeError, ValueError) as exc:
                raise QueryCatalogError(f"数据库命名查询目录校验失败：{document_path}: {exc}") from exc
            for query_id, definition in document.queries.items():
                if query_id in queries:
                    raise QueryCatalogError(f"数据库命名查询 id 重复：{query_id}")
                sql_path = ensure_within(
                    (document_path.parent / definition.sql_path).resolve(),
                    (input_root,),
                )
                if not sql_path.is_file():
                    raise QueryCatalogError(f"命名查询 {query_id} 的 SQL 文件不存在：{sql_path}")
                sql = sql_path.read_text(encoding="utf-8").strip()
                if not sql:
                    raise QueryCatalogError(f"命名查询 {query_id} 的 SQL 文件为空：{sql_path}")
                placeholders = set(_BIND_PARAMETER.findall(sql))
                declared = set(definition.parameters)
                if placeholders != declared:
                    missing = sorted(placeholders - declared)
                    unused = sorted(declared - placeholders)
                    details = []
                    if missing:
                        details.append(f"未声明参数={missing}")
                    if unused:
                        details.append(f"未使用参数={unused}")
                    raise QueryCatalogError(f"命名查询 {query_id} 参数契约不一致：{'; '.join(details)}")
                queries[query_id] = NamedQuery(
                    query_id=query_id,
                    database=definition.database,
                    sql_path=sql_path,
                    sql=sql,
                    parameters=definition.parameters,
                    kind=definition.kind,
                    target_table=definition.target_table,
                    max_rows=definition.max_rows,
                    max_affected_rows=definition.max_affected_rows,
                )
        return cls(queries)

    def get(self, query_id: str) -> NamedQuery:
        try:
            return self._queries[query_id]
        except KeyError as exc:
            raise QueryCatalogError(f"未找到数据库命名查询：{query_id}") from exc

    @property
    def query_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._queries))


def _discover_documents(paths: list[Path]) -> list[Path]:
    documents: list[Path] = []
    for path in paths:
        if path.is_dir():
            documents.extend(sorted(path.rglob("*.yaml")))
            documents.extend(sorted(path.rglob("*.yml")))
        elif path.suffix.lower() in {".yaml", ".yml"}:
            documents.append(path)
        else:
            raise QueryCatalogError(f"数据库命名查询输入必须是 YAML 文件或目录：{path}")
    return sorted(set(documents))


def _coerce_parameter(
    query_id: str,
    name: str,
    value: Any,
    definition: QueryParameter,
) -> Any:
    if value is None:
        if definition.required:
            raise QueryCatalogError(f"命名查询 {query_id} 的必填参数不得为空：{name}")
        return None
    try:
        if definition.type == "string":
            return str(value)
        if definition.type == "integer":
            if isinstance(value, bool):
                raise ValueError
            return int(value)
        if definition.type == "number":
            if isinstance(value, bool):
                raise ValueError
            return float(value)
        if definition.type == "decimal":
            if isinstance(value, bool):
                raise ValueError
            return Decimal(str(value))
        if definition.type == "boolean":
            if isinstance(value, bool):
                return value
            normalized = str(value).strip().lower()
            if normalized in {"true", "1", "yes"}:
                return True
            if normalized in {"false", "0", "no"}:
                return False
            raise ValueError
        if definition.type == "date":
            return value if isinstance(value, date) and not isinstance(value, datetime) else date.fromisoformat(str(value))
        if definition.type == "datetime":
            return value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if definition.type == "uuid":
            return value if isinstance(value, UUID) else UUID(str(value))
        if definition.type == "json":
            return json.loads(value) if isinstance(value, str) else value
    except (ValueError, TypeError, InvalidOperation, json.JSONDecodeError) as exc:
        raise QueryCatalogError(
            f"命名查询 {query_id} 参数 {name} 无法转换为 {definition.type}"
        ) from exc
    raise QueryCatalogError(f"命名查询 {query_id} 参数 {name} 使用了不支持的类型")
