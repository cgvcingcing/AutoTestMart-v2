"""YAML loading helpers."""

from pathlib import Path
from typing import Any

import yaml


def load_yaml(path: Path) -> Any:
    """Load a YAML file, returning an empty dict for empty files."""
    try:
        with path.open("r", encoding="utf-8") as file:
            return yaml.safe_load(file) or {}
    except UnicodeDecodeError:
        with path.open("r", encoding="gb18030") as file:
            return yaml.safe_load(file) or {}


def dump_yaml(path: Path, data: Any) -> None:
    """Write YAML data to a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        yaml.safe_dump(data, file, allow_unicode=True, sort_keys=False)
