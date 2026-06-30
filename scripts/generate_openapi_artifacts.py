"""Generate executable feature/case/dataset files from OpenAPI."""

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from bdd_framework.openapi_generator import generate_from_openapi


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate AI-BDD artifacts from OpenAPI operations.")
    parser.add_argument("--operation-id", help="Generate for one operationId only")
    args = parser.parse_args()

    artifacts = generate_from_openapi(operation_id=args.operation_id)
    for item in artifacts:
        print(f"feature: {item.feature_path}")
        print(f"case: {item.case_path}")
        print(f"dataset: {item.dataset_path}")
        print(f"case_id: {item.case_id}")
        print(f"datasets: {len(item.dataset_ids)}")


if __name__ == "__main__":
    main()
