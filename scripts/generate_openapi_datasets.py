"""Generate datasets from OpenAPI schemas."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from bdd_framework.data_generator import generate_datasets_from_openapi
from bdd_framework.artifact_config import output_dataset_dir
from bdd_framework.yaml_utils import dump_yaml


def main() -> None:
    datasets = generate_datasets_from_openapi()
    output = output_dataset_dir() / "openapi_generated_datasets.yaml"
    dump_yaml(output, {"datasets": datasets})
    print(f"generated {len(datasets)} datasets -> {output}")


if __name__ == "__main__":
    main()
