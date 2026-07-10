"""Load low-code API cases and datasets."""

from pathlib import Path
from typing import Any

from bdd_framework.artifact_config import output_case_dir, output_dataset_dir
from bdd_framework.data_resolver import expand_dataset_template_ids, resolve_external_dataset
from bdd_framework.data_sources import load_external_data
from bdd_framework.yaml_utils import load_yaml


class CaseNotFoundError(KeyError):
    """Raised when a case id cannot be found."""


class DatasetNotFoundError(KeyError):
    """Raised when a dataset id cannot be found."""


def _load_collection(directory: Path, root_key: str) -> dict[str, Any]:
    collection: dict[str, Any] = {}
    if not directory.exists():
        return collection

    for path in sorted(directory.glob("*.y*ml")):
        data = load_yaml(path)
        values = data.get(root_key, {})
        if not isinstance(values, dict):
            continue
        collection.update(values)
    return collection


def load_cases() -> dict[str, Any]:
    """Load all API case definitions."""
    return _load_collection(output_case_dir(), "cases")


def load_datasets() -> dict[str, Any]:
    """Load all API datasets."""
    return _load_collection(output_dataset_dir(), "datasets")


def get_case(case_id: str) -> dict[str, Any]:
    """Get a case definition by id."""
    cases = load_cases()
    if case_id not in cases:
        raise CaseNotFoundError(f"未找到接口用例：{case_id}")
    return cases[case_id]


def find_case(case_id: str) -> tuple[dict[str, Any], Path]:
    """Get a case definition and source path by id."""
    directory = output_case_dir()
    if directory.exists():
        for path in sorted(directory.glob("*.y*ml")):
            data = load_yaml(path)
            cases = data.get("cases", {})
            if case_id in cases:
                return cases[case_id], path
    raise CaseNotFoundError(f"未找到接口用例：{case_id}")


def get_dataset(dataset_id: str | None) -> dict[str, Any]:
    """Get a dataset by id. Empty id returns empty data."""
    if not dataset_id:
        return {}

    external = resolve_external_dataset(dataset_id, None, load_external_data())
    if external is not None:
        return external

    datasets = load_datasets()
    if dataset_id not in datasets:
        raise DatasetNotFoundError(f"未找到数据集：{dataset_id}")
    return datasets[dataset_id]


def get_dataset_for_case(dataset_id: str | None, case: dict[str, Any]) -> dict[str, Any]:
    """Get a dataset with case-aware operation mapping support."""
    if not dataset_id:
        return {}

    external = resolve_external_dataset(dataset_id, case, load_external_data())
    if external is not None:
        return external

    datasets = load_datasets()
    if dataset_id not in datasets:
        raise DatasetNotFoundError(f"未找到数据集：{dataset_id}")
    return datasets[dataset_id]


def expand_dataset_ids(template_id: str) -> list[str]:
    """Expand configured dataset template id to executable dataset ids."""
    return expand_dataset_template_ids(template_id, load_external_data())
