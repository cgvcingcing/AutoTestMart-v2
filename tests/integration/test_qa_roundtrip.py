"""Exercise independent CLI processes using simulated, external materials."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import yaml


def test_qa_cli_roundtrip_across_processes_and_working_directories(tmp_path):
    project = tmp_path / "simulated-external-project"
    project.mkdir()
    (project / "simulated.md").write_text("# Simulated material\nUsed only for the local draft roundtrip test.\n", encoding="utf-8")
    config = project / "qa-agent.yaml"
    config.write_text(yaml.safe_dump({"requirements": "simulated.md", "output_dir": "results"}), encoding="utf-8")
    environment = os.environ.copy()
    repository = str(Path(__file__).resolve().parents[2])
    environment["PYTHONPATH"] = os.pathsep.join([repository, environment.get("PYTHONPATH", "")])

    def cli(*args):
        result = subprocess.run([sys.executable, "-m", "bdd_framework.qa.cli", "--config", str(config), *args, "--json-output"], cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads(result.stdout)

    first = cli("start", "--mode", "review", "--mode", "api", "--mode", "report", "--title", "模拟资料批注流程")
    source = first["sources"][0]
    draft_file = project / "agent-draft.json"
    draft_file.write_text(json.dumps({
        "requirement_id": first["requirement_id"], "round_number": first["round_number"],
        "source_fingerprint": first["source_fingerprint"], "summary": "模拟资料已阅读，等待批注。",
        "sources": [{"path": source["path"], "digest": source["digest"]}],
    }, ensure_ascii=False), encoding="utf-8")
    cli("record", "--mode", "review", str(draft_file))
    published = cli("publish")
    assert published["phase"] == "awaiting_feedback"
    assert next(task for task in published["tasks"] if task["mode"] == "api")["status"] == "skipped"
    review = Path(published["review_file"])
    review.write_text(review.read_text(encoding="utf-8") + "\n模拟批注：保留需求草稿，本轮跳过接口资料。\n", encoding="utf-8")
    next_round = cli("feedback", str(review), "--mode", "review")
    assert next_round["round_number"] == 2 and next_round["phase"] == "working"
    assert "模拟批注" in next_round["feedback"][0]["diff"]
    draft = json.loads(draft_file.read_text(encoding="utf-8"))
    draft.update(round_number=2, source_fingerprint=next_round["source_fingerprint"], summary="已根据模拟批注修订需求草稿。")
    draft_file.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
    cli("record", "--mode", "review", str(draft_file))
    second = cli("publish")
    assert Path(second["result_file"]).exists() and Path(published["result_file"]).exists()
    assert cli("status")["session_id"] == first["session_id"]
    assert cli("stop")["phase"] == "stopped"
