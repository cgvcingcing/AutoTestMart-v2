"""Generate reviewable scenario-to-OpenAPI binding candidates."""

import argparse
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from bdd_framework.artifact_config import output_binding_dir, output_design_feature_dir
from bdd_framework.scenario_binding import generate_bindings
from bdd_framework.workspace_config import configure_workspace


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate reviewable scenario bindings.")
    parser.add_argument("--config", help="Absolute path to the external workspace config.")
    parser.add_argument("--project-fixtures", action="store_true", help="Use repository fixtures explicitly.")
    args = parser.parse_args()
    configure_workspace(args.config, project_fixtures=args.project_fixtures)

    results = generate_bindings(output_design_feature_dir(), output_binding_dir())
    for result in results:
        print(
            f"binding: {result.path} scenarios={result.binding_count} "
            f"confirmed={result.confirmed_count} blocked={result.blocked_count}"
        )
    if not results:
        print(f"no design feature found: {output_design_feature_dir()}")


if __name__ == "__main__":
    main()
