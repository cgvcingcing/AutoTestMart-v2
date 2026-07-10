"""Generate case/dataset assets from OpenAPI for later Binding compilation."""

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from bdd_framework.openapi_generator import generate_from_openapi
from bdd_framework.workspace_config import configure_workspace


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate AI-BDD case/dataset assets from OpenAPI operations.")
    parser.add_argument("--operation-id", help="Generate for one operationId only")
    parser.add_argument("--config", help="Absolute path to the external workspace config.")
    parser.add_argument("--project-fixtures", action="store_true", help="Use repository fixtures explicitly.")
    parser.add_argument("--no-features", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--include-operation-features",
        action="store_true",
        help="Generate operation-only diagnostic Features; allowed only with --project-fixtures.",
    )
    args = parser.parse_args()

    if args.include_operation_features and not args.project_fixtures:
        parser.error("--include-operation-features 仅允许与 --project-fixtures 一起用于框架诊断")

    configure_workspace(args.config, project_fixtures=args.project_fixtures)

    artifacts = generate_from_openapi(
        operation_id=args.operation_id,
        include_features=args.include_operation_features,
    )
    for item in artifacts:
        if item.feature_path is not None:
            print(f"feature: {item.feature_path}")
        print(f"case: {item.case_path}")
        print(f"dataset: {item.dataset_path}")
        print(f"case_id: {item.case_id}")
        print(f"datasets: {len(item.dataset_ids)}")


if __name__ == "__main__":
    main()
