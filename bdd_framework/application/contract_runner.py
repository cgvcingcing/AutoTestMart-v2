"""Schemathesis command construction for external OpenAPI contract checks."""

from __future__ import annotations

from pathlib import Path
import shutil
import sys
from typing import Mapping

from bdd_framework.config.models import RedactionConfig
from bdd_framework.config.redaction import REDACTED, redact_data
from bdd_framework.config.workspace import WorkspaceConfig


def find_schemathesis_executable() -> str | None:
    """Locate Schemathesis in the active Python environment or current PATH."""
    sibling = Path(sys.executable).with_name("schemathesis")
    if sibling.is_file():
        return str(sibling)
    return shutil.which("schemathesis")


def build_command(
    executable: str | Path,
    openapi: Path,
    base_url: str,
    checks: str,
    ndjson_path: Path,
    headers: Mapping[str, object] | None = None,
) -> list[str]:
    """Build a Schemathesis 4.x CLI command."""
    command = [
        str(executable),
        "run",
        str(openapi),
        "--url",
        base_url,
        "--checks",
        checks,
        "--report",
        "ndjson",
        "--report-ndjson-path",
        str(ndjson_path),
        "--no-color",
    ]
    for name, value in (headers or {}).items():
        command.extend(["--header", f"{name}:{value}"])
    return command


def printable_command(
    command: list[str],
    *,
    config: RedactionConfig | None = None,
    workspace: WorkspaceConfig | None = None,
) -> str:
    """Return a command representation without configured headers or URL credentials."""
    safe = list(command)
    for index, item in enumerate(safe[:-1]):
        if item in {"--header", "-H"}:
            name = safe[index + 1].partition(":")[0]
            safe[index + 1] = f"{name}:{REDACTED}"
    redaction = config or (workspace.model.security.redaction if workspace else RedactionConfig())
    return "$ " + " ".join(str(redact_data(item, config=redaction)) for item in safe)
