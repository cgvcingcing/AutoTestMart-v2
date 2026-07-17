"""SQLAlchemy Engine registry for direct external instance credentials and database grants."""

from __future__ import annotations

from typing import Any, Literal
from urllib.parse import urlsplit

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, URL


class DatabaseConfigurationError(ValueError):
    """Raised when a named database cannot be configured safely."""


class EngineRegistry:
    """Create pooled engines per granted database without exposing credentials."""

    def __init__(self, configs: dict[str, dict[str, Any]]):
        self._instances = {name: dict(value) for name, value in configs.items()}
        self._databases: dict[str, tuple[str, str]] = {}
        self._engines: dict[str, Engine] = {}
        for instance_name, instance in self._instances.items():
            for database_name in dict(instance.get("access", {})):
                normalized = _normalize_identifier(database_name)
                if normalized in self._databases:
                    previous = self._databases[normalized][1]
                    raise DatabaseConfigurationError(
                        f"数据库 {database_name} 同时归属于实例 {previous} 和 {instance_name}"
                    )
                self._databases[normalized] = (database_name, instance_name)

    def config(self, database: str) -> dict[str, Any]:
        database_name, instance_name = self._database_owner(database)
        instance = self._instances[instance_name]
        grant = dict(instance["access"][database_name])
        access = {
            name: {
                "tables": list(item.get("tables", [])),
                "permissions": list(item.get("permissions", [])),
            }
            for name, item in dict(instance.get("access", {})).items()
        }
        return {
            "database": database_name,
            "instance": instance_name,
            "dialect": "mysql",
            "tables": list(grant.get("tables", [])),
            "permissions": list(grant.get("permissions", [])),
            "access": access,
            "max_affected_rows": int(instance.get("max_affected_rows", 100)),
            "max_rows": int(instance.get("max_rows", 1000)),
            "evidence_max_rows": int(instance.get("evidence_max_rows", 20)),
        }

    def get(self, database: str, access: Literal["read", "write"] = "read") -> Engine:
        policy = self.config(database)
        permissions = set(policy["permissions"])
        if access == "read" and "select" not in permissions:
            raise DatabaseConfigurationError(f"数据库 {database} 未授权 SELECT")
        if access == "write" and not permissions.intersection({"insert", "update", "delete"}):
            raise DatabaseConfigurationError(f"数据库 {database} 未授权数据写入")
        normalized = _normalize_identifier(database)
        if normalized not in self._engines:
            self._engines[normalized] = self._create(database)
        return self._engines[normalized]

    def dispose(self) -> None:
        for engine in self._engines.values():
            engine.dispose()
        self._engines.clear()

    def _create(self, database: str) -> Engine:
        database_name, instance_name = self._database_owner(database)
        instance = self._instances[instance_name]
        try:
            raw_url = str(instance["url"])
            parsed = urlsplit(raw_url.removeprefix("jdbc:"))
            host = parsed.hostname
            port = parsed.port or 3306
            username = str(instance["username"])
            password = _secret_value(instance["password"])
            if parsed.scheme != "mysql" or not host or not username or not password:
                raise ValueError
            url = URL.create(
                "mysql+pymysql",
                username=username,
                password=password,
                host=host,
                port=port,
                database=database_name,
                query={"charset": "utf8mb4"},
            )
        except Exception:
            raise DatabaseConfigurationError(
                f"数据库实例 {instance_name} 配置无效，请检查 url/username/password"
            ) from None

        connect_args = {
            "connect_timeout": int(instance.get("connect_timeout_seconds", 5)),
            "read_timeout": int(instance.get("read_timeout_seconds", 15)),
        }
        try:
            return create_engine(
                url,
                pool_size=int(instance.get("pool_size", 5)),
                max_overflow=int(instance.get("max_overflow", 2)),
                pool_recycle=int(instance.get("pool_recycle_seconds", 1800)),
                pool_pre_ping=bool(instance.get("pool_pre_ping", True)),
                connect_args=connect_args,
                future=True,
            )
        except Exception:
            raise DatabaseConfigurationError(
                f"数据库 {database_name} Engine 创建失败，请检查实例配置与驱动"
            ) from None

    def _database_owner(self, database: str) -> tuple[str, str]:
        try:
            return self._databases[_normalize_identifier(database)]
        except KeyError as exc:
            raise DatabaseConfigurationError(f"未授权数据库：{database}") from exc


def _secret_value(value: Any) -> str:
    getter = getattr(value, "get_secret_value", None)
    return str(getter() if callable(getter) else value)


def _normalize_identifier(value: str) -> str:
    return str(value).strip("`\"").lower()
