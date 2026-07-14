"""Environment configuration loader for external API execution."""

from typing import Any

from bdd_framework.workspace_config import load_workspace_config


def load_env() -> dict[str, Any]:
    """Load real environment values from the active external config."""
    return load_workspace_config().environment()
