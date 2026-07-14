"""Install packaged Behave support into an external executable workspace."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import Path
import shutil


@dataclass(frozen=True)
class BehaveSupportPaths:
    environment: Path
    api_steps: Path
    database_steps: Path


def install_behave_support(feature_dir: Path) -> BehaveSupportPaths:
    """Copy packaged hooks and generic steps to an executable Feature directory."""
    target = feature_dir.expanduser().resolve()
    steps_dir = target / "steps"
    target.mkdir(parents=True, exist_ok=True)
    steps_dir.mkdir(parents=True, exist_ok=True)

    environment_path = target / "environment.py"
    steps_path = steps_dir / "api_steps.py"
    database_steps_path = steps_dir / "database_steps.py"
    _copy_resource("environment.py", environment_path)
    _copy_resource("api_steps.py", steps_path)
    _copy_resource("database_steps.py", database_steps_path)
    return BehaveSupportPaths(environment_path, steps_path, database_steps_path)


def _copy_resource(name: str, destination: Path) -> None:
    source = resources.files(__package__).joinpath(name)
    with source.open("rb") as source_stream, destination.open("wb") as destination_stream:
        shutil.copyfileobj(source_stream, destination_stream)
