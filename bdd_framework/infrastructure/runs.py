"""Stable, path-safe identities for isolated automation runs."""

from __future__ import annotations

from datetime import datetime, timezone
import re
from uuid import uuid4


RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def new_run_id(now: datetime | None = None) -> str:
    current = now or datetime.now(timezone.utc)
    return f"run-{current:%Y%m%dT%H%M%SZ}-{uuid4().hex[:8]}"


def validate_run_id(value: str) -> str:
    run_id = str(value).strip()
    if not RUN_ID_PATTERN.fullmatch(run_id):
        raise ValueError(f"invalid run_id: {value!r}")
    return run_id
