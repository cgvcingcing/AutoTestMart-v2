"""Generate clarification, normalized PRD, and BDD draft from raw requirement text."""

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from bdd_framework.ai_pipeline import generate_bdd, generate_clarification, generate_prd


def main() -> None:
    parser = argparse.ArgumentParser(description="Run template-based AI artifact pipeline.")
    parser.add_argument("raw", help="Raw requirement markdown/text path")
    parser.add_argument("--name", default="generated", help="Output artifact name")
    args = parser.parse_args()

    raw_path = Path(args.raw)
    clarification = PROJECT_ROOT / "docs_prd" / "clarification" / f"{args.name}_questions.md"
    prd = PROJECT_ROOT / "docs_prd" / "normalized_prd" / f"{args.name}_prd.md"
    bdd = PROJECT_ROOT / "features" / "generated" / f"{args.name}_draft.feature"

    generate_clarification(raw_path, clarification)
    generate_prd(raw_path, clarification, prd)
    generate_bdd(prd, bdd)

    print(f"clarification: {clarification}")
    print(f"prd: {prd}")
    print(f"bdd: {bdd}")


if __name__ == "__main__":
    main()

