from __future__ import annotations

import sys
from pathlib import Path

import pytest

FAKE_EXECUTOR_SCRIPT = r"""
import json, sys
from pathlib import Path

args = sys.argv[1:]
if not args:
    sys.exit(2)
cmd = args[0]

def get_opt(flag):
    if flag in args:
        idx = args.index(flag)
        if idx + 1 < len(args):
            return args[idx + 1]
    return None

if cmd == "manifest":
    print(json.dumps({
        "schema_version": "atm.executor.manifest.v1",
        "executor_id": "fake-domain-exec",
        "name": "模拟领域执行器",
        "version": "1.0.0",
        "result_schema_version": "atm.result.v1",
        "capabilities": [
            {
                "id": "audit",
                "command": ["audit"],
                "summary": "只读套件核验",
                "granularity": "suite",
                "mode": "read",
                "supports_dry_run": False,
                "result_flag": ["--result-format", "atm"],
                "supports_scenario_id": True,
                "supports_output_file": True,
                "credential_sources": ["local/db.env"]
            },
            {
                "id": "place",
                "command": ["place"],
                "summary": "写操作下单",
                "granularity": "single",
                "mode": "write",
                "supports_dry_run": True,
                "dry_run_flag": "--check",
                "side_effects": ["POST /orders/submit (创建测试订单)"],
                "result_flag": ["--result-format", "atm"],
                "supports_scenario_id": True,
                "supports_output_file": True,
                "credential_sources": ["local/account.env"]
            }
        ]
    }, ensure_ascii=False))
    sys.exit(0)

out_path = get_opt("--output")
scn_id = get_opt("--scenario-id")

if "--broken-json" in args:
    print("not valid json", file=sys.stdout)
    print("stderr failure details", file=sys.stderr)
    sys.exit(2)

if cmd == "audit":
    leak = "Bearer supersecrettoken12345" if "--leak-secret" in args else "clean"
    payload = {
        "schema_version": "atm.result.v1",
        "executor_id": "fake-domain-exec",
        "capability": "audit",
        "scenario_id": scn_id,
        "status": "failed",
        "mode": "read",
        "dry_run": False,
        "target_origins": {"db": "ro-db"},
        "summary": {"total": 2, "passed": 1, "failed": 1, "headline": "1 passed, 1 failed"},
        "items": [
            {
                "item_id": "CASE-1",
                "title": "正常单核验",
                "category": "核验",
                "status": "passed",
                "identifiers": {"order_codes": ["ORD-001"]},
                "note": leak,
            },
            {
                "item_id": "CASE-2",
                "title": "异常单核验",
                "category": "核验",
                "status": "failed",
                "identifiers": {"order_codes": ["ORD-002"]},
                "findings": [{
                    "code": "AMOUNT_MISMATCH",
                    "severity": "error",
                    "source": "db",
                    "target": "ORDER",
                    "expected": "100",
                    "actual": "90",
                    "message": "金额不匹配",
                    "hint": "核对优惠分摊"
                }]
            }
        ],
        "meta": {"executor_version": "1.0.0"}
    }
    text = json.dumps(payload, ensure_ascii=False)
    if out_path:
        Path(out_path).write_text(text, encoding="utf-8")
    print(text)
    sys.exit(1)

if cmd == "place":
    is_dry = "--check" in args
    payload = {
        "schema_version": "atm.result.v1",
        "executor_id": "fake-domain-exec",
        "capability": "place",
        "scenario_id": scn_id,
        "status": "dry_run" if is_dry else "passed",
        "mode": "read" if is_dry else "write",
        "dry_run": is_dry,
        "summary": {"total": 1, "passed": 1, "headline": "ok"},
        "items": [{
            "item_id": "place-1",
            "scenario_id": scn_id,
            "title": "下单回归",
            "status": "dry_run" if is_dry else "passed",
            "identifiers": {"order_codes": [] if is_dry else ["ORD-999"]},
        }],
        "meta": {"seed": 42, "executor_version": "1.0.0"}
    }
    text = json.dumps(payload, ensure_ascii=False)
    if out_path:
        Path(out_path).write_text(text, encoding="utf-8")
    print(text)
    sys.exit(0)
"""


@pytest.fixture
def fake_executor_registry(tmp_path: Path) -> Path:
    script = tmp_path / "fake_exec.py"
    script.write_text(FAKE_EXECUTOR_SCRIPT, encoding="utf-8")
    reg = tmp_path / "executors.yaml"
    reg.write_text(
        f"executors:\n  fake:\n    command: ['{sys.executable}', '{script}']\n    cwd: '{tmp_path}'\n    timeout_seconds: 30\n",
        encoding="utf-8",
    )
    return reg
