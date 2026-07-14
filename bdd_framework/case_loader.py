"""Load and validate versioned API cases and datasets from the external workspace."""

from __future__ import annotations

from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from bdd_framework.artifact_config import output_case_dir, output_dataset_dir
from bdd_framework.data_resolver import expand_dataset_template_ids, resolve_external_dataset
from bdd_framework.data_sources import load_external_data
from bdd_framework.domain import ASSET_SCHEMA_VERSION, ApiCase, Dataset, OpenApiOperationIdentity
from bdd_framework.yaml_utils import load_yaml


class AssetValidationError(ValueError):
    """Raised when a persisted execution asset violates the public contract."""


class CaseNotFoundError(KeyError):
    """Raised when a case id cannot be found."""


class DatasetNotFoundError(KeyError):
    """Raised when a dataset id cannot be found."""


ModelT = TypeVar("ModelT", bound=BaseModel)


def _validated_collection(directory: Path, root_key: str, model: type[ModelT]) -> dict[str, dict[str, Any]]:
    collection: dict[str, dict[str, Any]] = {}
    if not directory.exists():
        return collection
    for path in sorted(directory.rglob("*.y*ml")):
        data = load_yaml(path)
        if not isinstance(data, dict) or data.get("schema_version") != ASSET_SCHEMA_VERSION:
            raise AssetValidationError(f"{path}: 资产集合 schema_version 必须为 {ASSET_SCHEMA_VERSION}")
        values = data.get(root_key)
        if not isinstance(values, dict):
            raise AssetValidationError(f"{path}: {root_key} 必须为对象")
        for asset_id, raw in values.items():
            if asset_id in collection:
                raise AssetValidationError(f"{root_key} id 重复：{asset_id}")
            try:
                normalized = model.model_validate(raw).model_dump(mode="python")
            except ValidationError as exc:
                raise AssetValidationError(f"{path}: {asset_id} 校验失败：{exc}") from exc
            normalized["id"] = str(asset_id)
            collection[str(asset_id)] = normalized
    return collection


def load_cases() -> dict[str, dict[str, Any]]:
    return _validated_collection(output_case_dir(), "cases", ApiCase)


def load_datasets() -> dict[str, dict[str, Any]]:
    return _validated_collection(output_dataset_dir(), "datasets", Dataset)


def get_case(case_id: str) -> dict[str, Any]:
    cases = load_cases()
    if case_id not in cases:
        raise CaseNotFoundError(f"未找到接口用例：{case_id}")
    return cases[case_id]


def find_case(case_id: str) -> tuple[dict[str, Any], Path]:
    directory = output_case_dir()
    if directory.exists():
        for path in sorted(directory.rglob("*.y*ml")):
            data = load_yaml(path)
            cases = data.get("cases", {}) if isinstance(data, dict) else {}
            if case_id in cases:
                case = ApiCase.model_validate(cases[case_id]).model_dump(mode="python")
                case["id"] = case_id
                return case, path
    raise CaseNotFoundError(f"未找到接口用例：{case_id}")


def _assert_dataset_ownership(dataset: dict[str, Any], case: dict[str, Any], dataset_id: str) -> None:
    if dataset.get("case_id") != case.get("id"):
        raise AssetValidationError(f"数据集 {dataset_id} 属于 {dataset.get('case_id')}，不能用于 {case.get('id')}")
    case_identity = OpenApiOperationIdentity.model_validate(case.get("openapi", {}))
    dataset_identity = OpenApiOperationIdentity.model_validate(dataset.get("operation", {}))
    if dataset_identity != case_identity:
        raise AssetValidationError(f"数据集 {dataset_id} 的 OpenAPI operation 与用例不一致")
    if dataset.get("unresolved_fields"):
        raise AssetValidationError(f"数据集 {dataset_id} 尚有未解决字段：{dataset['unresolved_fields']}")


def get_dataset(dataset_id: str | None) -> dict[str, Any]:
    if not dataset_id:
        return {}
    datasets = load_datasets()
    if dataset_id not in datasets:
        raise DatasetNotFoundError(f"未找到数据集：{dataset_id}")
    return datasets[dataset_id]


def get_dataset_for_case(dataset_id: str | None, case: dict[str, Any]) -> dict[str, Any]:
    """Return executable values after enforcing generated dataset ownership."""
    if not dataset_id:
        return {}
    external = resolve_external_dataset(dataset_id, case, load_external_data())
    if external is not None:
        return external
    dataset = get_dataset(dataset_id)
    _assert_dataset_ownership(dataset, case, dataset_id)
    return dict(dataset.get("values", {}))


def get_dataset_asset_for_case(dataset_id: str, case: dict[str, Any]) -> dict[str, Any]:
    dataset = get_dataset(dataset_id)
    _assert_dataset_ownership(dataset, case, dataset_id)
    return dataset


def expand_dataset_ids(template_id: str) -> list[str]:
    return expand_dataset_template_ids(template_id, load_external_data())
