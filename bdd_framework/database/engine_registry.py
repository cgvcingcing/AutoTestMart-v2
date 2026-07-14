"""Lazy SQLAlchemy Engine registry backed by environment-only URLs."""

from __future__ import annotations

import os
from typing import Any, Literal

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url


class DatabaseConfigurationError(ValueError):
    """Raised when a named database cannot be configured safely."""


class EngineRegistry:
    """Create and reuse pooled Engines without exposing credential URLs."""

    def __init__(self, configs: dict[str, dict[str, Any]]):
        self._configs = {name: dict(value) for name, value in configs.items()}
        self._engines: dict[tuple[str, str], Engine] = {}

    def config(self, database: str) -> dict[str, Any]:
        try:
            return dict(self._configs[database])
        except KeyError as exc:
            raise DatabaseConfigurationError(f"未配置数据库：{database}") from exc

    def get(self, database: str, access: Literal["read", "write"] = "read") -> Engine:
        key = (database, access)
        if key not in self._engines:
            self._engines[key] = self._create(database, access)
        return self._engines[key]

    def dispose(self) -> None:
        for engine in self._engines.values():
            engine.dispose()
        self._engines.clear()

    def _create(self, database: str, access: Literal["read", "write"]) -> Engine:
        config = self.config(database)
        if access == "write":
            self._validate_write_boundary(database, config)
            url_env = str(config["write_url_env"])
        else:
            url_env = str(config["url_env"])
        raw_url = os.environ.get(url_env)
        if not raw_url:
            raise DatabaseConfigurationError(
                f"数据库 {database} 的连接环境变量未设置：{url_env}"
            )
        try:
            url = make_url(raw_url)
        except Exception as exc:
            raise DatabaseConfigurationError(
                f"数据库 {database} 的连接环境变量不是有效 SQLAlchemy URL：{url_env}"
            ) from exc

        expected_dialect = str(config.get("dialect", "mysql"))
        actual_dialect = url.get_backend_name()
        if actual_dialect != expected_dialect:
            raise DatabaseConfigurationError(
                f"数据库 {database} 的 URL 方言必须为 {expected_dialect}，实际为 {actual_dialect}"
            )
        if expected_dialect == "mysql":
            if url.drivername == "mysql":
                url = url.set(drivername="mysql+pymysql")
            elif url.get_driver_name() != "pymysql":
                raise DatabaseConfigurationError(
                    f"数据库 {database} 必须使用 PyMySQL 驱动，不允许 {url.get_driver_name()}"
                )

        connect_args: dict[str, Any] = {}
        if expected_dialect == "mysql":
            connect_args.update(
                connect_timeout=int(config.get("connect_timeout_seconds", 5)),
                read_timeout=int(config.get("read_timeout_seconds", 15)),
            )
        try:
            return create_engine(
                url,
                pool_size=int(config.get("pool_size", 5)),
                max_overflow=int(config.get("max_overflow", 2)),
                pool_recycle=int(config.get("pool_recycle_seconds", 1800)),
                pool_pre_ping=bool(config.get("pool_pre_ping", True)),
                connect_args=connect_args,
                future=True,
            )
        except Exception as exc:
            raise DatabaseConfigurationError(
                f"数据库 {database} Engine 创建失败，请检查 {url_env} 与驱动配置"
            ) from exc

    @staticmethod
    def _validate_write_boundary(database: str, config: dict[str, Any]) -> None:
        if not bool(config.get("write_enabled", False)):
            raise DatabaseConfigurationError(f"数据库 {database} 未显式启用写能力")
        if not config.get("write_url_env"):
            raise DatabaseConfigurationError(f"数据库 {database} 未配置独立 write_url_env")
        guard_env = str(config.get("write_guard_env", ""))
        allowed_values = {str(item) for item in config.get("write_guard_allowed_values", [])}
        actual_value = os.environ.get(guard_env) if guard_env else None
        if not guard_env or not allowed_values or actual_value not in allowed_values:
            raise DatabaseConfigurationError(
                f"数据库 {database} 写环境保护未通过：请检查 {guard_env or 'write_guard_env'}"
            )
