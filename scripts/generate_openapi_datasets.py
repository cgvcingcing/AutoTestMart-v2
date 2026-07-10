"""Generate datasets from OpenAPI schemas."""

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from bdd_framework.data_generator import generate_datasets_from_openapi
from bdd_framework.artifact_config import output_dataset_dir
from bdd_framework.yaml_utils import dump_yaml
from bdd_framework.generation_manifest import record_generated
from bdd_framework.workspace_config import configure_workspace


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate datasets from external OpenAPI schemas.")
    parser.add_argument("--config", help="Absolute path to the external workspace config.")
    parser.add_argument("--project-fixtures", action="store_true", help="Use repository fixtures explicitly.")
    args = parser.parse_args()
    configure_workspace(args.config, project_fixtures=args.project_fixtures)
    datasets = generate_datasets_from_openapi()
    output = output_dataset_dir() / "api_generated_datasets.yaml"
    dump_yaml(output, {"datasets": datasets})
    record_generated([output], "dataset")
    print(f"generated {len(datasets)} datasets -> {output}")


if __name__ == "__main__":
    main()
