from __future__ import annotations

import csv
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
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
        design_dir = input_root / "bdd-design"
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
        config_path = workspace / "ai-bdd.yaml"
        config_path.write_text(
            yaml.safe_dump(
                {
                    "version": "2.0",
                    "workspace": {
                        "input_root": str(input_root),
                        "generated_root": str(generated_root),
                        "runtime_root": str(runtime_root),
                        "report_root": str(report_root),
                    },
                    "inputs": {"openapi": ["openapi"], "bdd_design": ["bdd-design"]},
                    "outputs": {
                        "bdd_design_scaffold": "bdd-design-scaffold",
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
                        "fail_on_unresolved_binding": True,
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )

        candidate = subprocess.run(
            [
                sys.executable,
                "-m",
                "bdd_framework",
                "--config",
                str(config_path),
                "binding",
                "generate",
            ],
            cwd=PROJECT_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        assert candidate.returncode == 0, candidate.stdout + candidate.stderr
        binding_path = binding_dir / "ping.bindings.yaml"
        binding_document = yaml.safe_load(binding_path.read_text(encoding="utf-8"))
        binding = binding_document["bindings"][0]
        candidate = binding["operation_candidates"][0]
        binding["binding_status"] = "confirmed"
        binding["operations"] = [
            {
                "sequence": 1,
                **{
                    key: candidate[key]
                    for key in ("source_id", "operation_id", "method", "path")
                },
                "case_id": "api.ping",
                "dataset_id": "api.ping.positive",
                "assertions": [
                    {"type": "status_code", "expected": 200},
                    {"type": "jsonpath_equals", "jsonpath": "$.status", "expected": "ok"},
                    {"type": "schema"},
                ],
            }
        ]
        binding["review"] = {
            "confirmed_by": "integration-test",
            "confirmed_at": "2026-07-10",
            "notes": "pipeline smoke",
        }
        binding_path.write_text(
            yaml.safe_dump(binding_document, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "bdd_framework",
                "--config",
                str(config_path),
                "pipeline",
            ],
            cwd=PROJECT_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )

        assert completed.returncode == 0, completed.stdout + completed.stderr
        compiled = generated_root / "executable-features" / "ping.feature"
        assert compiled.exists()
        assert (
            '使用数据集 "api.ping.positive"、操作序号 1 执行接口用例 "api.ping"'
            in compiled.read_text(encoding="utf-8")
        )
        quality_dir = report_root / "quality-coverage"
        trace_path = quality_dir / "requirement_execution_trace_matrix.csv"
        with trace_path.open(encoding="utf-8") as file:
            rows = list(csv.DictReader(file))
        assert rows[0]["scenario_id"] == "SCN-PING-001"
        assert rows[0]["binding_status"] == "confirmed"
        assert rows[0]["execution_status"] == "passed"
        assert (quality_dir / "unified_quality_report.md").exists()
        assert not (runtime_root / "allure-results").exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
