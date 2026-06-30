"""Run Schemathesis against an OpenAPI document when a real base URL is available."""

import argparse
from pathlib import Path
import subprocess
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Schemathesis contract tests.")
    parser.add_argument("openapi", help="OpenAPI file path, for example api_specs/openapi/auth.openapi.yaml")
    parser.add_argument("--base-url", required=True, help="Real service base URL")
    parser.add_argument("--checks", default="all", help="Schemathesis checks, default: all")
    args = parser.parse_args()

    schemathesis = PROJECT_ROOT / "venv" / "bin" / "schemathesis"
    command = [
        str(schemathesis),
        "run",
        args.openapi,
        "--base-url",
        args.base_url,
        "--checks",
        args.checks,
    ]
    print("$ " + " ".join(command))
    subprocess.run(command, cwd=PROJECT_ROOT, check=True)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)

