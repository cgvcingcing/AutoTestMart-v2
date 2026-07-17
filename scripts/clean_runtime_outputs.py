"""Compatibility wrapper for the renamed AI-BDD artifact cleanup script."""

import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.clean_ai_bdd_artifacts import main


if __name__ == "__main__":
    print("Deprecated: use scripts/clean_ai_bdd_artifacts.py for generated AI-BDD artifact cleanup.")
    main()
