"""Environment configuration loader for external API execution."""

from typing import Any

from bdd_framework.workspace_config import load_workspace_config


def load_env() -> dict[str, Any]:
    """Load real environment values from the active external config."""
    env = load_workspace_config().environment()
    if "headers" not in env:
        access_token = env.get("access_token")
        env["headers"] = {"Authorization": f"Bearer {access_token}"} if access_token else {}
    return env
