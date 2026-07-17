"""YAML loading helpers."""

from pathlib import Path
from typing import Any

import yaml

from bdd_framework.infrastructure.files import atomic_write_text


def load_yaml(path: Path) -> Any:
    """Load a YAML file, returning an empty dict for empty files."""
    try:
        with path.open("r", encoding="utf-8") as file:
            return yaml.safe_load(file) or {}
    except UnicodeDecodeError:
        with path.open("r", encoding="gb18030") as file:
            return yaml.safe_load(file) or {}


def dump_yaml(path: Path, data: Any) -> None:
    """Atomically write YAML data to a file."""
    atomic_write_text(
        path,
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
    )
