"""Compile confirmed scenario bindings into executable Features."""

import argparse
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from bdd_framework.artifact_config import output_binding_dir, output_feature_dir
from bdd_framework.feature_compiler import BindingCompilationError, compile_bindings
from bdd_framework.workspace_config import configure_workspace, load_workspace_config


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile confirmed scenario bindings.")
    parser.add_argument("--config", help="Absolute path to the external workspace config.")
    parser.add_argument("--project-fixtures", action="store_true", help="Use repository fixtures explicitly.")
    parser.add_argument("--allow-unresolved", action="store_true", help="Compile confirmed bindings without failing on others.")
    args = parser.parse_args()
    configure_workspace(args.config, project_fixtures=args.project_fixtures)
    strict = bool(load_workspace_config().behavior("fail_on_unresolved_binding", True)) and not args.allow_unresolved
    result = compile_bindings(output_binding_dir(), output_feature_dir(), fail_on_unresolved=strict)
    for path in result.feature_paths:
        print(f"feature: {path}")
    for item in result.skipped:
        print(f"skipped: {item}")
    for item in result.blockers:
        print(f"unresolved: {item}")


if __name__ == "__main__":
    try:
        main()
    except BindingCompilationError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(3)
