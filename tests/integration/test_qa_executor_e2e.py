from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from bdd_framework.qa.cli import main


def test_shortcut_and_session_executor_plan_report_and_analysis_e2e(tmp_path: Path, fake_executor_registry: Path) -> None:
    runner = CliRunner()
    exec_reg = fake_executor_registry

    # 1. Zero-config executor discovery
    listed = runner.invoke(main, ["executors", "list", "--executors", str(exec_reg), "--json-output"])
    assert listed.exit_code == 0, listed.output
    data = json.loads(listed.output)
    assert len(data) == 1
    assert data[0]["manifest"]["executor_id"] == "fake-domain-exec"

    # 2. Zero-config plan create -> unapproved run (skips write, runs read) -> approve -> full run
    spec_file = tmp_path / "plan-spec.json"
    spec_file.write_text(
        json.dumps({
            "title": "快捷回归计划",
            "entries": [
                {"executor": "fake", "capability": "audit", "scenario_map": {"CASE-1": "@SCN-1", "CASE-2": "@SCN-2"}},
                {"executor": "fake", "capability": "place", "scenario_id": "@SCN-3"},
            ],
            "manual_scenarios": ["@SCN-4"],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    out_dir = tmp_path / "deliverables"
    created = runner.invoke(
        main,
        ["plan", "create", "--spec", str(spec_file), "--executors", str(exec_reg), "--output-dir", str(out_dir), "--json-output"],
    )
    assert created.exit_code == 0, created.output
    plan_json = Path(json.loads(created.output)["json_file"])
    assert Path(json.loads(created.output)["md_file"]).is_file()

    # Unapproved run
    run1 = runner.invoke(
        main,
        ["plan", "run", str(plan_json), "--executors", str(exec_reg), "--output-dir", str(out_dir), "--json-output"],
    )
    assert run1.exit_code == 0, run1.output
    rpt1 = json.loads(run1.output)
    assert rpt1["report"]["counts"]["skipped"] == 1
    assert rpt1["report"]["counts"]["failed"] == 1
    assert Path(rpt1["files"]["html"]).is_file()

    # Approve and run again
    approved = runner.invoke(main, ["plan", "approve", str(plan_json), "--note", "允许执行下单"])
    assert approved.exit_code == 0, approved.output
    run2 = runner.invoke(
        main,
        ["plan", "run", str(plan_json), "--executors", str(exec_reg), "--output-dir", str(out_dir), "--json-output"],
    )
    assert run2.exit_code == 0, run2.output
    rpt2 = json.loads(run2.output)
    assert rpt2["report"]["counts"]["skipped"] == 0
    assert rpt2["report"]["counts"]["passed"] == 2
    assert rpt2["report"]["counts"]["failed"] == 1

    # 3. Zero-config report build directly from standalone result JSON + manual checklist
    standalone_res = tmp_path / "manual_result.json"
    standalone_res.write_text(
        json.dumps({
            "schema_version": "atm.result.v1",
            "executor_id": "fake-domain-exec",
            "capability": "place",
            "status": "passed",
            "mode": "write",
            "items": [{"item_id": "single-1", "scenario_id": "@SCN-9", "title": "手跑单", "status": "passed"}],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    built = runner.invoke(
        main,
        ["report", "build", "--result", str(standalone_res), "--title", "手跑汇总", "--output-dir", str(out_dir), "--json-output"],
    )
    assert built.exit_code == 0, built.output
    assert Path(json.loads(built.output)["files"]["html"]).is_file()

    # 4. Full session mode unlocks Mode.ANALYSIS after plan run records run evidence
    proj = tmp_path / "qa-project"
    req_dir = proj / "reqs"
    req_dir.mkdir(parents=True)
    (req_dir / "prd.md").write_text("# 分摊需求\n全场券按可用商品分摊。\n", encoding="utf-8")
    cfg = proj / "qa-agent.yaml"
    cfg.write_text(
        f"requirements: ./reqs\noutput_dir: '{out_dir}'\nexecutors: '{exec_reg}'\n",
        encoding="utf-8",
    )
    started = runner.invoke(
        main,
        ["--config", str(cfg), "start", "--mode", "design", "--mode", "analysis", "--json-output"],
    )
    assert started.exit_code == 0, started.output
    session = json.loads(started.output)
    analysis_task = next(t for t in session["tasks"] if t["mode"] == "analysis")
    assert analysis_task["status"] == "skipped"

    # Running a read-only plan bound to config records run evidence and unlocks Mode.ANALYSIS
    ro_plan_create = runner.invoke(
        main,
        ["--config", str(cfg), "plan", "create", "--call", "fake:audit", "--output-dir", str(out_dir), "--json-output"],
    )
    assert ro_plan_create.exit_code == 0, ro_plan_create.output
    ro_plan_file = json.loads(ro_plan_create.output)["json_file"]
    ro_run = runner.invoke(
        main,
        ["--config", str(cfg), "plan", "run", ro_plan_file, "--output-dir", str(out_dir), "--json-output"],
    )
    assert ro_run.exit_code == 0, ro_run.output

    # Now recording an analysis draft succeeds!
    status_after = json.loads(runner.invoke(main, ["--config", str(cfg), "status", "--json-output"]).output)
    analysis_after = next(t for t in status_after["tasks"] if t["mode"] == "analysis")
    assert analysis_after["status"] == "pending"

    draft_path = tmp_path / "analysis-draft.json"
    draft_path.write_text(
        json.dumps({
            "requirement_id": status_after["requirement_id"],
            "round_number": status_after["round_number"],
            "source_fingerprint": status_after["source_fingerprint"],
            "status": "drafted",
            "summary": "已基于 fake-domain-exec 失败证据定位 AMOUNT_MISMATCH 根因。",
            "details": "CASE-2 期望 100 实际 90，建议核对优惠分摊。",
            "questions": [],
            "sources": [],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    recorded = runner.invoke(main, ["--config", str(cfg), "record", "--mode", "analysis", str(draft_path)])
    assert recorded.exit_code == 0, recorded.output
