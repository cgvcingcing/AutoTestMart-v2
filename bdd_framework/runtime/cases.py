"""Load and validate versioned API cases and datasets from the external workspace."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from bdd_framework.config.workspace import WorkspaceConfig, load_workspace_config
from bdd_framework.runtime.data_resolver import resolve_external_dataset
from bdd_framework.runtime.data_sources import load_external_data
from bdd_framework.domain import ASSET_SCHEMA_VERSION, ApiCase, Dataset, OpenApiOperationIdentity
from bdd_framework.infrastructure.yaml import load_yaml


class AssetValidationError(ValueError):
    """Raised when a persisted execution asset violates the public contract."""


class CaseNotFoundError(KeyError):
    """Raised when a case id cannot be found."""


class DatasetNotFoundError(KeyError):
    """Raised when a dataset id cannot be found."""


ModelT = TypeVar("ModelT", bound=BaseModel)


@dataclass(frozen=True)
class RuntimeAssetSnapshot:
    """Run-scoped immutable references to validated execution assets."""

    cases: dict[str, dict[str, Any]]
    datasets: dict[str, dict[str, Any]]
    external_data: dict[str, Any]
    workspace: WorkspaceConfig | None = None
    dynamic_external_data: bool = False

    @classmethod
    def load(cls, workspace: WorkspaceConfig) -> "RuntimeAssetSnapshot":
        dynamic_external_data = any(
            source.get("type") == "sql_query"
            for source in workspace.environment().get("data_sources", []) or []
        )
        return cls(
            cases=load_cases(workspace),
            datasets=load_datasets(workspace),
            external_data=(
                {} if dynamic_external_data else load_external_data(workspace)
            ),
            workspace=workspace,
            dynamic_external_data=dynamic_external_data,
        )

    def case(self, case_id: str) -> dict[str, Any]:
        if case_id not in self.cases:
            raise CaseNotFoundError(f"未找到接口用例：{case_id}")
        return self.cases[case_id]

    def dataset_for_case(self, dataset_id: str | None, case: dict[str, Any]) -> dict[str, Any]:
        if not dataset_id:
            return {}
        if dataset_id not in self.datasets:
            raise DatasetNotFoundError(f"未找到数据集：{dataset_id}")
        dataset = self.datasets[dataset_id]
        _assert_dataset_ownership(dataset, case, dataset_id)
        external_data = self.external_data
        if self.dynamic_external_data:
            if self.workspace is None:
                raise RuntimeError("动态 SQL 数据源缺少 workspace")
            external_data = load_external_data(self.workspace)
        external = resolve_external_dataset(dataset_id, case, external_data)
        return external if external is not None else dict(dataset.get("values", {}))


def _validated_collection_with_sources(
    directory: Path,
    root_key: str,
    model: type[ModelT],
) -> tuple[dict[str, dict[str, Any]], dict[str, Path]]:
    collection: dict[str, dict[str, Any]] = {}
    sources: dict[str, Path] = {}
    if not directory.exists():
        return collection, sources
    for path in sorted(
        item
        for item in directory.rglob("*")
        if item.is_file() and item.suffix.lower() in {".yaml", ".yml"}
    ):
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
            sources[str(asset_id)] = path
    return collection, sources


def _validated_collection(directory: Path, root_key: str, model: type[ModelT]) -> dict[str, dict[str, Any]]:
    collection, _ = _validated_collection_with_sources(directory, root_key, model)
    return collection


def load_cases(workspace: WorkspaceConfig | None = None) -> dict[str, dict[str, Any]]:
    config = workspace or load_workspace_config()
    return _validated_collection(config.case_dir(), "cases", ApiCase)


def load_datasets(workspace: WorkspaceConfig | None = None) -> dict[str, dict[str, Any]]:
    config = workspace or load_workspace_config()
    return _validated_collection(config.dataset_dir(), "datasets", Dataset)


def get_case(case_id: str, workspace: WorkspaceConfig | None = None) -> dict[str, Any]:
    cases = load_cases(workspace)
    if case_id not in cases:
        raise CaseNotFoundError(f"未找到接口用例：{case_id}")
    return cases[case_id]


def find_case(
    case_id: str,
    workspace: WorkspaceConfig | None = None,
) -> tuple[dict[str, Any], Path]:
    directory = (workspace or load_workspace_config()).case_dir()
    cases, sources = _validated_collection_with_sources(directory, "cases", ApiCase)
    if case_id in cases:
        return cases[case_id], sources[case_id]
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


def get_dataset(
    dataset_id: str | None,
    workspace: WorkspaceConfig | None = None,
) -> dict[str, Any]:
    if not dataset_id:
        return {}
    datasets = load_datasets(workspace)
    if dataset_id not in datasets:
        raise DatasetNotFoundError(f"未找到数据集：{dataset_id}")
    return datasets[dataset_id]


def get_dataset_for_case(
    dataset_id: str | None,
    case: dict[str, Any],
    workspace: WorkspaceConfig | None = None,
) -> dict[str, Any]:
    """Return executable values after enforcing generated dataset ownership."""
    if not dataset_id:
        return {}
    dataset = get_dataset(dataset_id, workspace)
    _assert_dataset_ownership(dataset, case, dataset_id)
    external = resolve_external_dataset(dataset_id, case, load_external_data(workspace))
    if external is not None:
        return external
    return dict(dataset.get("values", {}))


def get_dataset_asset_for_case(
    dataset_id: str,
    case: dict[str, Any],
    workspace: WorkspaceConfig | None = None,
) -> dict[str, Any]:
    dataset = get_dataset(dataset_id, workspace)
    _assert_dataset_ownership(dataset, case, dataset_id)
    return dataset
