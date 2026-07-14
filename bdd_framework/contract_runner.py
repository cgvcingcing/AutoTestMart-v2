"""Schemathesis command construction for external OpenAPI contract checks."""

from __future__ import annotations

from pathlib import Path
import shutil
import sys
from typing import Mapping

from bdd_framework.redaction import REDACTED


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


def printable_command(command: list[str]) -> str:
    """Return a command representation that never exposes configured headers."""
    safe = list(command)
    for index, item in enumerate(safe[:-1]):
        if item in {"--header", "-H"}:
            name = safe[index + 1].partition(":")[0]
            safe[index + 1] = f"{name}:{REDACTED}"
    return "$ " + " ".join(safe)
