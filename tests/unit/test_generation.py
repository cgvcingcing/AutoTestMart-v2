from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from bdd_framework.config.workspace import WorkspaceConfigError, load_workspace_config
from bdd_framework.generation.mapping import (
    MappingError,
    build_templates_document,
    load_mapping_sidecar,
)
from bdd_framework.generation.service import generate_controlled_data
from bdd_framework.runtime.data_sources import load_external_data

VALID_MAPPING = """\
templates:
  orders:
    dataset_prefix: mall.create_order.generated
    source: {name: orders}
    mapping:
      productId: product_id
      quantity: quantity
      channel: {const: APP}
    expand: {limit: 200}
"""

ORDER_SPEC = """\
name: orders
seed: 7
tables:
  products:
    rows: 6
    columns:
      product_id: {type: int, unique: true, min: 1000, max: 9999}
      price: {type: float, min: 10, max: 999}
  orders:
    rows: 20
    columns:
      order_id: {type: int, unique: true, min: 1}
      product_id: {type: foreign_key}
      quantity: {type: int, min: 1, max: 9}
relationships:
  - "products.product_id → orders.product_id"
"""


def _generated_workspace(workspace_factory, *, spec: str = ORDER_SPEC, mapping: str | None = VALID_MAPPING):
    roots = workspace_factory(
        inputs={
            "openapi": ["openapi"],
            "raw_requirements": ["requirements/raw"],
            "bdd_design": ["bdd-design"],
            "generated_data": ["generated-data"],
        }
    )
    generated = roots["inputs"] / "generated-data"
    recipes = generated / "recipes"
    recipes.mkdir(parents=True, exist_ok=True)
    (recipes / "orders.spec.yaml").write_text(spec, encoding="utf-8")
    if mapping is not None:
        (recipes / "orders.mapping.yaml").write_text(mapping, encoding="utf-8")
    anchors = generated / "anchors"
    anchors.mkdir(exist_ok=True)
    (anchors / "products.csv").write_text(
        "product_id,price\n1001,59\n1002,129\n1003,19\n", encoding="utf-8"
    )
    return roots, load_workspace_config()


def _write_data_sources(workspace) -> None:
    config = yaml.safe_load(workspace.config_path.read_text(encoding="utf-8"))
    config["data_sources"] = [
        {"name": "generated-tables", "type": "csv_dir", "path": "generated-data/tables"},
        {"name": "generated-templates", "type": "yaml", "path": "generated-data/templates.yaml"},
    ]
    workspace.config_path.write_text(
        yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )


def test_mapping_sidecar_accepts_valid_templates(tmp_path: Path):
    path = tmp_path / "orders.mapping.yaml"
    path.write_text(VALID_MAPPING, encoding="utf-8")

    templates = load_mapping_sidecar(path)

    assert set(templates) == {"orders"}
    assert templates["orders"]["dataset_prefix"] == "mall.create_order.generated"


@pytest.mark.parametrize(
    "payload, message",
    [
        ("- just-a-list\n", "必须是对象"),
        ("templates: []\n", "templates 必须是对象"),
        ("templates:\n  orders:\n    dataset_prefix: ''\n    source: {name: orders}\n    mapping: {a: b}\n", "dataset_prefix"),
        ("templates:\n  orders:\n    dataset_prefix: p\n    source: {}\n    mapping: {a: b}\n", "source.name"),
        ("templates:\n  orders:\n    dataset_prefix: p\n    source: {name: orders}\n", "mapping"),
        (
            "templates:\n  orders:\n    dataset_prefix: p\n    source: {name: orders}\n    mapping: {a: b}\n    expand: {limit: 0}\n",
            "expand.limit",
        ),
    ],
)
def test_mapping_sidecar_rejects_invalid_templates(tmp_path: Path, payload: str, message: str):
    path = tmp_path / "orders.mapping.yaml"
    path.write_text(payload, encoding="utf-8")

    with pytest.raises(MappingError, match=message):
        load_mapping_sidecar(path)


def test_build_templates_document_rejects_duplicate_ids():
    with pytest.raises(MappingError, match="模板 id 冲突"):
        build_templates_document({
            "first": {"orders": {"dataset_prefix": "p", "source": {"name": "orders"}, "mapping": {"a": "b"}}},
            "second": {"orders": {"dataset_prefix": "q", "source": {"name": "orders"}, "mapping": {"a": "b"}}},
        })


def test_generate_requires_configured_generated_data_input(workspace_factory):
    workspace_factory()
    workspace = load_workspace_config()

    with pytest.raises(WorkspaceConfigError, match="inputs.generated_data 未配置"):
        generate_controlled_data(workspace)


def test_generate_rejects_unknown_recipe(workspace_factory):
    _, workspace = _generated_workspace(workspace_factory)

    with pytest.raises(WorkspaceConfigError, match="未找到造数配方"):
        generate_controlled_data(workspace, recipe="missing")


def test_generate_writes_tables_templates_oracle_and_runs(workspace_factory):
    pytest.importorskip("misata")
    roots, workspace = _generated_workspace(workspace_factory)

    results = generate_controlled_data(workspace)

    generated = roots["inputs"] / "generated-data"
    assert [result.recipe for result in results] == ["orders"]
    assert results[0].mode == "schema"
    assert results[0].seed == 7
    for table in ("products", "orders"):
        assert (generated / "tables" / f"{table}.csv").is_file()
    templates = yaml.safe_load((generated / "templates.yaml").read_text(encoding="utf-8"))
    assert templates["dataset_templates"]["orders"]["dataset_prefix"] == "mall.create_order.generated"
    assert (generated / "oracle" / "orders.json").is_file()
    runs = yaml.safe_load((generated / "runs.yaml").read_text(encoding="utf-8"))["runs"]
    assert len(runs) == 1
    assert runs[0]["recipe"] == "orders"
    assert runs[0]["seed"] == 7
    assert runs[0]["engine_version"]

    first_pass = (generated / "tables" / "orders.csv").read_bytes()
    generate_controlled_data(workspace)
    assert (generated / "tables" / "orders.csv").read_bytes() == first_pass
    runs = yaml.safe_load((generated / "runs.yaml").read_text(encoding="utf-8"))["runs"]
    assert len(runs) == 2


def test_generate_mimic_anchors_real_data(workspace_factory):
    pytest.importorskip("misata")
    spec = "mimic:\n  anchor: anchors/products.csv\n  rows: 12\n  seed: 3\n"
    roots, workspace = _generated_workspace(workspace_factory, spec=spec)

    results = generate_controlled_data(workspace)

    generated = roots["inputs"] / "generated-data"
    assert results[0].mode == "mimic"
    assert results[0].seed == 3
    assert (generated / "tables" / "products.csv").is_file()


def test_generated_tables_resolve_through_existing_data_sources(workspace_factory):
    pytest.importorskip("misata")
    roots, workspace = _generated_workspace(workspace_factory)
    generate_controlled_data(workspace)
    _write_data_sources(workspace)
    workspace = load_workspace_config()

    merged = load_external_data(workspace)

    assert "orders" in merged["tables"]
    assert merged["tables"]["orders"], "orders 表应为非空"
    assert merged["dataset_templates"]["orders"]["dataset_prefix"] == "mall.create_order.generated"
    assert "product_id" in merged["value_pools"]


def test_config_level_dataset_templates_merge_into_external_data(workspace_factory):
    workspace_factory()
    workspace = load_workspace_config()
    config = yaml.safe_load(workspace.config_path.read_text(encoding="utf-8"))
    config["dataset_templates"] = {
        "shared": {"dataset_prefix": "demo.shared", "source": {"name": "any"}, "mapping": {"a": "a"}}
    }
    workspace.config_path.write_text(
        yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )

    merged = load_external_data(load_workspace_config())

    assert merged["dataset_templates"]["shared"]["dataset_prefix"] == "demo.shared"


def test_generate_rejects_cross_recipe_table_collisions(workspace_factory):
    roots, workspace = _generated_workspace(workspace_factory)
    recipes = roots["inputs"] / "generated-data" / "recipes"
    (recipes / "another.spec.yaml").write_text(
        "name: another\nseed: 1\ntables:\n  orders:\n    rows: 2\n    columns:\n"
        "      order_id: {type: int, unique: true}\n",
        encoding="utf-8",
    )

    with pytest.raises(WorkspaceConfigError, match="表名冲突：orders 同时由"):
        generate_controlled_data(workspace)
    assert not (roots["inputs"] / "generated-data" / "tables").exists() or not list(
        (roots["inputs"] / "generated-data" / "tables").glob("*.csv")
    ), "冲突应在写盘前拒绝"


def test_full_rebuild_removes_stale_recipe_outputs(workspace_factory):
    pytest.importorskip("misata")
    roots, workspace = _generated_workspace(workspace_factory)
    generate_controlled_data(workspace)
    generated = roots["inputs"] / "generated-data"
    assert (generated / "tables" / "orders.csv").is_file()

    (generated / "recipes" / "orders.spec.yaml").unlink()
    (generated / "recipes" / "members.spec.yaml").write_text(
        "name: members\nseed: 2\ntables:\n  members:\n    rows: 3\n    columns:\n"
        "      member_id: {type: int, unique: true}\n",
        encoding="utf-8",
    )

    generate_controlled_data(workspace)

    assert not (generated / "tables" / "orders.csv").exists()
    assert (generated / "tables" / "members.csv").is_file()
    assert not (generated / "oracle" / "orders.json").exists()


def test_recipe_mode_refuses_to_overwrite_other_recipes_table(workspace_factory):
    pytest.importorskip("misata")
    roots, workspace = _generated_workspace(workspace_factory)
    generate_controlled_data(workspace)
    recipes = roots["inputs"] / "generated-data" / "recipes"
    (recipes / "extra.spec.yaml").write_text(
        "name: extra\nseed: 4\ntables:\n  extras:\n    rows: 2\n    columns:\n"
        "      extra_id: {type: int, unique: true}\n",
        encoding="utf-8",
    )
    generate_controlled_data(workspace, recipe="extra")
    # 让 extra 也产出 orders 表：orders.csv 归属配方 orders，单配方重建必须拒绝
    (recipes / "extra.spec.yaml").write_text(
        "name: extra\nseed: 4\ntables:\n  orders:\n    rows: 2\n    columns:\n"
        "      order_id: {type: int, unique: true}\n",
        encoding="utf-8",
    )

    with pytest.raises(WorkspaceConfigError, match="完整重建"):
        generate_controlled_data(workspace, recipe="extra")


def test_recipe_mode_regenerates_own_tables(workspace_factory):
    pytest.importorskip("misata")
    roots, workspace = _generated_workspace(workspace_factory)
    generate_controlled_data(workspace)
    generated = roots["inputs"] / "generated-data"

    generate_controlled_data(workspace, recipe="orders")

    assert (generated / "tables" / "orders.csv").is_file()
    assert (generated / "tables" / "products.csv").is_file()
