from __future__ import annotations

import csv
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import threading

import pytest
import yaml


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class _PingHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - required by BaseHTTPRequestHandler
        if self.path != "/ping":
            self.send_error(404)
            return
        payload = json.dumps({"status": "ok"}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format, *args):  # noqa: A002 - inherited API name
        return


def test_full_external_pipeline_smoke(tmp_path):
    try:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _PingHandler)
    except PermissionError:
        pytest.skip("sandbox does not allow binding a local loopback test server")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        workspace = tmp_path / "external-workspace"
        input_root = workspace / "inputs"
        generated_root = workspace / "generated"
        runtime_root = workspace / "runtime"
        report_root = workspace / "reports"
        openapi_dir = input_root / "openapi"
        design_dir = generated_root / "bdd-design"
        binding_dir = generated_root / "bindings"
        openapi_dir.mkdir(parents=True)
        design_dir.mkdir(parents=True)
        binding_dir.mkdir(parents=True)

        openapi_path = openapi_dir / "ping.openapi.yaml"
        openapi_path.write_text(
            """openapi: 3.0.3
info:
  title: Pipeline Ping
  version: 1.0.0
paths:
  /ping:
    get:
      operationId: getPing
      summary: 查询服务状态
      responses:
        "200":
          description: 服务正常
          content:
            application/json:
              schema:
                type: object
                required: [status]
                properties:
                  status:
                    type: string
""",
            encoding="utf-8",
        )
        design_path = design_dir / "ping.feature"
        design_path.write_text(
            """# language: zh-CN
@design-bdd
功能: 服务状态

  @SCN-PING-001 @REQ-PING-001 @api
  场景: 服务可用时返回正常状态
    假如 服务已经启动
    当 用户查询服务状态
    那么 接口响应应表示服务正常
""",
            encoding="utf-8",
        )
        binding_path = binding_dir / "ping.bindings.yaml"
        binding_path.write_text(
            yaml.safe_dump(
                {
                    "version": "1.0",
                    "source_feature": str(design_path.resolve()),
                    "bindings": [
                        {
                            "requirement": {"requirement_ids": ["REQ-PING-001"]},
                            "scenario": {
                                "scenario_id": "SCN-PING-001",
                                "name": "服务可用时返回正常状态",
                            },
                            "automation_scope": "api",
                            "binding_status": "confirmed",
                            "operation_candidates": [],
                            "operations": [
                                {
                                    "sequence": 1,
                                    "operation_id": "getPing",
                                    "case_id": "api.ping",
                                    "dataset_id": "api.ping.positive",
                                    "assertions": [
                                        {"type": "status_code", "expected": 200},
                                        {"type": "jsonpath_equals", "jsonpath": "$.status", "expected": "ok"},
                                        {"type": "schema"},
                                    ],
                                }
                            ],
                            "examples": [],
                            "review": {
                                "confirmed_by": "integration-test",
                                "confirmed_at": "2026-07-10",
                                "notes": "pipeline smoke",
                            },
                            "unresolved": [],
                        }
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        config_path = workspace / "ai-bdd.yaml"
        config_path.write_text(
            yaml.safe_dump(
                {
                    "version": "1.0",
                    "workspace": {
                        "input_root": str(input_root),
                        "generated_root": str(generated_root),
                        "runtime_root": str(runtime_root),
                        "report_root": str(report_root),
                    },
                    "inputs": {"openapi": ["openapi"]},
                    "outputs": {
                        "bdd_design": "bdd-design",
                        "bindings": "bindings",
                        "executable_features": "executable-features",
                        "cases": "cases",
                        "datasets": "datasets",
                        "quality_reports": "quality-coverage",
                        "allure_results": "allure-results",
                        "allure_report": "allure-report",
                    },
                    "environment": {
                        "base_url": f"http://127.0.0.1:{server.server_port}",
                        "headers": {},
                    },
                    "behavior": {
                        "clean_before_run": True,
                        "allow_project_fallback": False,
                        "fail_on_missing_input": True,
                        "fail_on_invalid_openapi": True,
                        "fail_on_unresolved_binding": True,
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )

        completed = subprocess.run(
            [
                str(PROJECT_ROOT / "venv" / "bin" / "python"),
                "scripts/run_ai_bdd_pipeline.py",
                "--config",
                str(config_path),
            ],
            cwd=PROJECT_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )

        assert completed.returncode == 0, completed.stdout + completed.stderr
        compiled = generated_root / "executable-features" / "ping.feature"
        assert compiled.exists()
        assert '使用数据集 "api.ping.positive" 执行接口用例 "api.ping"' in compiled.read_text(encoding="utf-8")
        quality_dir = report_root / "quality-coverage"
        trace_path = quality_dir / "requirement_execution_trace_matrix.csv"
        with trace_path.open(encoding="utf-8") as file:
            rows = list(csv.DictReader(file))
        assert rows[0]["scenario_id"] == "SCN-PING-001"
        assert rows[0]["binding_status"] == "confirmed"
        assert rows[0]["execution_status"] == "passed"
        assert (quality_dir / "unified_quality_report.md").exists()
        assert (runtime_root / "allure-results").exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
