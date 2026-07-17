"""Project path helpers for AI-BDD runtime."""

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEST_DATA_DIR = PROJECT_ROOT / "test_data"
CASE_DIR = TEST_DATA_DIR / "cases"
DATASET_DIR = TEST_DATA_DIR / "datasets"
PARAM_DIR = TEST_DATA_DIR / "params"
API_SPEC_DIR = PROJECT_ROOT / "api_specs"
OPENAPI_DIR = API_SPEC_DIR / "openapi"
REPORT_DIR = PROJECT_ROOT / "reports"
QUALITY_REPORT_DIR = REPORT_DIR / "quality_coverage"

