"""Environment configuration loader for real API execution."""

from typing import Any

from bdd_framework.paths import TEST_DATA_DIR
from bdd_framework.yaml_utils import load_yaml


def load_env() -> dict[str, Any]:
    """Load real environment values from test_data/env/real.yaml."""
    path = TEST_DATA_DIR / "env" / "real.yaml"
    if not path.exists():
        raise FileNotFoundError(f"未找到真实环境配置：{path}")
    data = load_yaml(path)
    env = data.get("env", data)
    if "headers" not in env:
        access_token = env.get("access_token")
        env["headers"] = {"Authorization": f"Bearer {access_token}"} if access_token else {}
    return env
