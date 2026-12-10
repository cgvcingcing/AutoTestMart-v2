from __future__ import annotations

from pathlib import Path

import pytest

from bdd_framework.qa.checklist import (
    export_manual_checklist,
    load_scenarios_from_file,
    parse_manual_checklist,
)
from bdd_framework.qa.config import QAError
from bdd_framework.qa.executors import load_executors_registry
from bdd_framework.qa.plan import (
    PlanSpecItem,
    approve_plan,
    build_execution_plan,
    execute_plan,
    is_write_approved,
    load_plan,
    render_execution_plan_md,
    save_plan,
)

SAMPLE_GHERKIN = """
## 测试设计

```gherkin
Feature: 订单分摊核验

  @SCN-SPLIT-01 @api-indirect
  Scenario: 全场券正确分摊
    Given 购物车包含可用与不可用商品
    When 用户提交订单
    Then 全场券仅分摊到可用销售单元

  @SCN-SPLIT-02 @e2e-pending
  Scenario: 页面展示优惠明细
    Given 订单已提交
    When 用户查看订单详情页
    Then 页面展示优惠明细金额

  @SCN-SPLIT-03 @unresolved
  Scenario: 特殊活动边界待确认
    Given 活动规则待产品确认
    When 用户下单
    Then 按最终口径结算
```
"""


def test_checklist_export_and_parse_roundtrip(tmp_path: Path) -> None:
    src = tmp_path / "design.md"
    src.write_text(SAMPLE_GHERKIN, encoding="utf-8")

    scenarios = load_scenarios_from_file(src)
    assert [s["scenario_id"] for s in scenarios] == ["@SCN-SPLIT-01", "@SCN-SPLIT-02", "@SCN-SPLIT-03"]

    md = export_manual_checklist(scenarios, title="订单分摊", requirement_id="req-1234567890abcdef")
    assert "@SCN-SPLIT-01" in md
    assert "@SCN-SPLIT-02" in md

    filled = md.replace(
        "## @SCN-SPLIT-01 · 全场券正确分摊\n- 范围：`@api-indirect` | 模块：订单分摊核验\n- 核心步骤：\n  - Given 购物车包含可用与不可用商品\n  - When 用户提交订单\n  - Then 全场券仅分摊到可用销售单元\n- 状态：[ ] 通过  [ ] 失败  [ ] 阻塞  [ ] 跳过  [ ] 观察\n- 单号或备注：",
        "## @SCN-SPLIT-01 · 全场券正确分摊\n- 范围：`@api-indirect` | 模块：订单分摊核验\n- 核心步骤：\n  - Given 购物车包含可用与不可用商品\n  - When 用户提交订单\n  - Then 全场券仅分摊到可用销售单元\n- 状态：[x] 通过  [ ] 失败  [ ] 阻塞  [ ] 跳过  [ ] 观察\n- 单号或备注：订单号 5626330001",
    ).replace(
        "## @SCN-SPLIT-02 · 页面展示优惠明细\n- 范围：`@e2e-pending` | 模块：订单分摊核验\n- 核心步骤：\n  - Given 订单已提交\n  - When 用户查看订单详情页\n  - Then 页面展示优惠明细金额\n- 状态：[ ] 通过  [ ] 失败  [ ] 阻塞  [ ] 跳过  [ ] 观察\n- 单号或备注：",
        "## @SCN-SPLIT-02 · 页面展示优惠明细\n- 范围：`@e2e-pending` | 模块：订单分摊核验\n- 核心步骤：\n  - Given 订单已提交\n  - When 用户查看订单详情页\n  - Then 页面展示优惠明细金额\n- 状态：[x] 失败  [ ] 阻塞  [ ] 跳过  [ ] 观察\n- 单号或备注：优惠明细漏展示运费券",
    )
    checklist_path = tmp_path / "filled.md"
    checklist_path.write_text(filled, encoding="utf-8")

    items = parse_manual_checklist(checklist_path)
    assert len(items) == 3
    assert items[0].status == "passed"
    assert items[0].identifiers.get("order_codes") == ["5626330001"]
    assert items[1].status == "failed"
    assert items[1].findings[0].code == "MANUAL_CHECK_FAILED"
    assert items[2].status == "untested"


def test_plan_tiered_gating_and_fingerprint_invalidation(tmp_path: Path, fake_executor_registry: Path) -> None:
    registry = load_executors_registry(fake_executor_registry)

    plan = build_execution_plan(
        title="混合读写计划",
        specs=[
            PlanSpecItem(executor="fake", capability="audit", scenario_map={"CASE-1": "@SCN-1"}),
            PlanSpecItem(executor="fake", capability="place", scenario_id="@SCN-2"),
        ],
        registry=registry,
        manual_scenarios=["@SCN-3"],
    )
    assert plan.requires_write_approval is True
    assert is_write_approved(plan) is False

    md = render_execution_plan_md(plan)
    assert "写操作清单" in md
    assert "POST /orders/submit" in md
    assert "只读与离线核验清单" in md

    # Unapproved execution: read-only runs, write is safely skipped
    first_results = execute_plan(plan, registry)
    assert [r.status for r in first_results] == ["failed", "skipped"]
    assert first_results[1].items[0].status == "skipped"

    # After explicit approval: write runs too
    approved = approve_plan(plan, note="同意执行写步骤")
    assert is_write_approved(approved) is True
    json_path, _ = save_plan(approved, tmp_path / "plan.json", tmp_path / "plan.md")
    reloaded = load_plan(json_path)
    second_results = execute_plan(reloaded, registry)
    assert [r.status for r in second_results] == ["failed", "passed"]
    assert second_results[1].items[0].identifiers["order_codes"] == ["ORD-999"]

    # Tampering invalidates fingerprint
    tampered = reloaded.model_copy(deep=True)
    tampered.entries[1].args.append("--extra")
    assert is_write_approved(tampered) is False
    with pytest.raises(QAError, match="指纹失效"):
        execute_plan(tampered, registry)
