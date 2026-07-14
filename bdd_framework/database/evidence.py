"""Safe, SQL-free evidence payloads for database checks."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from bdd_framework.database.executor import MutationResult, QueryResult
from bdd_framework.redaction import redact_data


def build_query_evidence(
    result: QueryResult,
    *,
    assertion: dict[str, Any] | None = None,
    attempts: int = 1,
    evidence_max_rows: int = 20,
) -> dict[str, Any]:
    """Build report evidence without connection URLs, credentials, or SQL text."""
    payload = {
        "query_id": result.query_id,
        "database": result.database,
        "parameters": result.parameters,
        "row_count": result.row_count,
        "rows": result.rows[:evidence_max_rows],
        "evidence_rows_truncated": result.row_count > evidence_max_rows,
        "duration_ms": result.duration_ms,
        "attempts": attempts,
        "assertion": assertion or {},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    return redact_data(payload)


def build_mutation_evidence(result: MutationResult) -> dict[str, Any]:
    """Build an auditable mutation record without SQL or connection details."""
    payload = {
        "mutation_id": result.mutation_id,
        "kind": result.kind,
        "database": result.database,
        "target_table": result.target_table,
        "parameters": result.parameters,
        "affected_rows": result.affected_rows,
        "duration_ms": result.duration_ms,
        "committed": result.committed,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    return redact_data(payload)
