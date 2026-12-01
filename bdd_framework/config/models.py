"""Redaction configuration models shared across local QA tooling."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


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
    "pwd",
    "secret",
    "client-secret",
    "client_secret",
    "session",
    "sessionid",
    "session_id",
    "session_key",
    "jsessionid",
    "jwt",
    "credential",
    "credentials",
    "ticket",
    "sign",
    "signature",
    "auth",
    "auth_code",
    "access_key",
    "secret_key",
    "private_key",
    "app_key",
    "app_secret",
    "passport",
]


class RedactionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    keys: list[str] = Field(default_factory=lambda: list(DEFAULT_SENSITIVE_KEYS))
    query_parameters: list[str] = Field(
        default_factory=lambda: [
            "access_token",
            "api_key",
            "token",
            "sign",
            "signature",
            "ticket",
            "jwt",
            "auth_code",
            "session_key",
            "jsessionid",
        ]
    )
    mask: str = "***REDACTED***"
    max_text_length: int = Field(default=20000, ge=256)
    include_response_body: bool = True
    max_response_body_bytes: int = Field(default=1_000_000, ge=1024, le=50_000_000)
