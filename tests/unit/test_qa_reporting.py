from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from bdd_framework.qa.config import QAError
from bdd_framework.qa.contracts import (
    ErrorDetail,
    ExecutionResult,
    ResultFinding,
    ResultItem,
    ResultSummary,
)
from bdd_framework.qa.reporting import (
    aggregate_report,
    render_report_html,
    render_report_markdown,
    write_report_bundle,
)


def _sample_results() -> list[ExecutionResult]:
    return [
        ExecutionResult(
            executor_id="splitpay-ordercheck",
            capability="audit-order",
            status="failed",
            mode="read",
            duration_ms=520.0,
            target_origins={"db": "mall_order (read-only)"},
            summary=ResultSummary(total=1, failed=1, headline="金额链断裂"),
            items=[
                ResultItem(
                    item_id="fixture-retention",
                    scenario_id="@SCN-SPLIT-01",
                    title="立减金余额链校验",
                    category="优惠分摊",
                    status="failed",
                    identifiers={"order_codes": ["5626330001"]},
                    findings=[
                        ResultFinding(
                            code="ORDER_BALANCE_CHAIN_BROKEN",
                            severity="error",
                            source="db",
                            target="ORDER/RETENTION",
                            expected="4800",
                            actual="5000",
                            message="立减金扣减前余额错误",
                            hint="核对立减金轮次继承",
                        )
                    ],
                    details={"summaries": [{"batch": 1, "allocated_amount": 200}]},
                )
            ],
            meta={"executor_version": "2.1.0", "seed": 1001},
        ),
        ExecutionResult(
            executor_id="rx-direct-order",
            capability="route-test",
            status="observed",
            mode="write",
            duration_ms=1450.0,
            target_origins={"acgi": "test-acgi"},
            summary=ResultSummary(total=2, passed=1, observed=1, headline="1 pass, 1 observed"),
            items=[
                ResultItem(
                    item_id="RT-01",
                    scenario_id="@SCN-RX-01",
                    title="常规单品分流",
                    category="节点3",
                    status="passed",
                ),
                ResultItem(
                    item_id="RT-03",
                    scenario_id="@SCN-RX-03",
                    title="单SKU买2件口径",
                    category="节点3",
                    status="observed",
                    findings=[
                        ResultFinding(
                            code="ROUTE_OBSERVATION",
                            severity="warning",
                            source="routing",
                            message="单 SKU 买 2 件未排除桃子，需确认产品口径",
                        )
                    ],
                ),
            ],
            meta={"executor_version": "0.4.0"},
        ),
        ExecutionResult(
            executor_id="rx-direct-order",
            capability="direct",
            status="error",
            mode="write",
            duration_ms=120.0,
            error=ErrorDetail(code="AUTH_FAILED", step="login", message="测试账号登录失败"),
        ),
    ]


def test_aggregate_render_html_md_and_validate_inline_js(tmp_path: Path) -> None:
    manual = [
        ResultItem(
            item_id="@SCN-UI-01",
            scenario_id="@SCN-UI-01",
            title="前端 <script>alert(1)</script> 展示检查",
            category="UI",
            status="blocked",
            channel="manual",
            note="测试环境页面暂未发版",
        )
    ]
    scenarios = [
        {"scenario_id": "@SCN-SPLIT-01", "name": "立减金余额链校验", "scope": "@api-indirect", "feature": "分摊"},
        {"scenario_id": "@SCN-UNTESTED", "name": "尚未覆盖的边界场景", "scope": "@e2e-pending", "feature": "边界"},
    ]

    report = aggregate_report(
        _sample_results(),
        manual_items=manual,
        scenarios=scenarios,
        title="联合回归 </script> 验收",
    )
    assert report.counts.total == 6
    assert report.counts.executed == 4
    assert report.counts.not_executed == 2
    assert report.counts.failed == 1
    assert report.counts.error == 1
    assert report.counts.observed == 1
    assert report.counts.passed == 1
    assert report.counts.blocked == 1
    assert report.counts.untested == 1
    assert [g.code for g in report.finding_groups] == ["AUTH_FAILED", "ORDER_BALANCE_CHAIN_BROKEN", "ROUTE_OBSERVATION"]

    md = render_report_markdown(report)
    assert "ORDER_BALANCE_CHAIN_BROKEN" in md
    assert "未执行与跳过项" in md
    assert "@SCN-UNTESTED" in md

    html_doc = render_report_html(report)
    # Zero external CDN links and safe HTML/script escaping
    assert "http://" not in html_doc and "https://" not in html_doc
    assert "<script>alert(1)</script>" not in html_doc
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_doc
    assert "一键复制缺陷摘要" in html_doc

    # Validate inline JavaScript syntax with node --check if available
    scripts = re.findall(r"<script>(.*?)</script>", html_doc, flags=re.DOTALL)
    assert len(scripts) == 1
    if shutil.which("node"):
        js_file = tmp_path / "report_check.js"
        js_file.write_text(scripts[0], encoding="utf-8")
        proc = subprocess.run(["node", "--check", str(js_file)], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, proc.stderr

    written = write_report_bundle(report, output_dir=tmp_path / "out", stem="unified-test")
    assert Path(written["html"]).is_file()
    assert Path(written["md"]).is_file()
    assert Path(written["json"]).is_file()


def test_write_report_bundle_rejects_in_repo_directory() -> None:
    report = aggregate_report([], title="empty")
    repo_root = Path(__file__).resolve().parents[2]
    with pytest.raises(QAError, match="框架仓库之外"):
        write_report_bundle(report, output_dir=repo_root / "out", stem="bad")
