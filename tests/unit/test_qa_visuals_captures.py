from __future__ import annotations

import base64
from io import BytesIO
import json
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from bdd_framework.qa.checks import check_gherkin
from bdd_framework.qa.cli import main
from bdd_framework.qa.config import QAError, load_config
from bdd_framework.qa.inputs import read_source
from bdd_framework.qa.models import Draft, Mode, SourceRef, TaskPlan
from bdd_framework.qa.service import current_session, publish_round, record_draft, start_session

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def data_uri(raw: bytes = PNG) -> str:
    return "data:image/png;base64," + base64.b64encode(raw).decode()


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "simulated-project"
    (root / "materials").mkdir(parents=True)
    (root / "api").mkdir()
    (root / "qa-agent.yaml").write_text(yaml.safe_dump({
        "requirements": "materials", "interfaces": "api", "output_dir": "results",
    }), encoding="utf-8")
    return root


def doc_to_html_page(images: list[str]) -> str:
    figures = "".join(f'<p><img alt="原型图 {index}" src="{source}"></p><p>图 {index} 后的说明</p>'
                      for index, source in enumerate(images, 1))
    return (
        '<html><head><title>Simulated</title><style>.x{}</style></head><body>'
        '<nav class="sidebar"><div class="side-head">SIDEBAR_TITLE</div><nav id="toc"><a>TOC_ENTRY</a></nav>'
        '<button>全部展开</button></nav>'
        '<main class="main"><div class="wrap"><article class="content"><div class="hero-meta"><span>生成于 CHIP</span></div><h1>模拟需求</h1>'
        f'<p>正文规则</p>{figures}<div class="foot">由 doc-to-html 生成</div></article></div></main>'
        '<button id="totop">↑</button><script>SECRET_ACTIVE_CODE</script></body></html>'
    )


def test_embedded_images_are_exported_numbered_and_chrome_is_skipped(project):
    page = project / "materials" / "page.html"
    page.write_text(doc_to_html_page([data_uri(), data_uri(PNG + b"")]), encoding="utf-8")
    assets = project / ".qa-agent" / "visuals"
    source = read_source(page, "requirements", assets)
    assert source.status == "text"
    assert "正文规则" in source.text and "[图片 01：原型图 1]" in source.text and "[图片 02：原型图 2]" in source.text
    for chrome in ("CHIP", "SIDEBAR_TITLE", "TOC_ENTRY", "全部展开", "doc-to-html", "SECRET_ACTIVE_CODE"):
        assert chrome not in source.text
    assert [image.index for image in source.images] == [1, 2]
    assert source.images[1].near_text == "图 1 后的说明"
    assert all(Path(path).is_file() and Path(path).is_relative_to(assets) for path in source.visuals)
    assert Path(source.visuals[0]).read_bytes() == PNG


def test_unexportable_images_produce_one_note_per_reason(project):
    page = project / "materials" / "page.html"
    remote = "https://example.invalid/never-fetch.png"
    page.write_text(doc_to_html_page([remote] * 9 + ["data:image/svg+xml;base64,PHN2Zz4="]), encoding="utf-8")
    source = read_source(page, "requirements", project / ".qa-agent" / "visuals")
    assert not source.visuals
    remote_notes = [note for note in source.notes if "远程图片" in note]
    assert remote_notes == ["9 张图片：远程图片未下载，需要另存为本地图片或由交互端核对。"]
    assert any("SVG" in note for note in source.notes)


def test_html_with_embedded_images_requires_visual_reading_and_reports_it(project):
    (project / "materials" / "page.html").write_text(doc_to_html_page([data_uri()]), encoding="utf-8")
    config = load_config(project / "qa-agent.yaml")
    session = start_session(config, [TaskPlan(mode=Mode.REVIEW), TaskPlan(mode=Mode.REPORT)])
    source = session.sources[0]
    assert source.images and source.status == "text"

    def draft(reviewed: bool) -> Draft:
        return Draft(requirement_id=session.requirement_id, round_number=1, source_fingerprint=session.source_fingerprint,
                     summary="Simulated review", sources=[SourceRef(path=source.path, digest=source.digest, visuals_reviewed=reviewed)])

    with pytest.raises(QAError, match="1 张图片"):
        record_draft(config, Mode.REVIEW, draft(False))
    record_draft(config, Mode.REVIEW, draft(True))
    result = Path(publish_round(config).result_file).read_text(encoding="utf-8")
    assert "图片 1 张，草稿已声明逐张阅读。" in result


def test_changed_embedded_image_changes_material_version(project):
    page = project / "materials" / "page.html"
    assets = project / ".qa-agent" / "visuals"
    page.write_text(doc_to_html_page([data_uri()]), encoding="utf-8")
    before = read_source(page, "requirements", assets)
    page.write_text(doc_to_html_page([data_uri(PNG + b"\0")]), encoding="utf-8")
    after = read_source(page, "requirements", assets)
    assert before.digest != after.digest


def test_long_image_is_tiled_and_blank_tiles_are_skipped(project):
    Image = pytest.importorskip("PIL.Image")
    ImageDraw = pytest.importorskip("PIL.ImageDraw")
    image = Image.new("RGB", (800, 5000), "white")
    draw = ImageDraw.Draw(image)
    for top in range(0, 2500, 40):
        draw.text((20, top), f"line {top}", fill="black")
    buffer = BytesIO()
    image.save(buffer, "PNG")
    page = project / "materials" / "page.html"
    page.write_text(doc_to_html_page([data_uri(buffer.getvalue())]), encoding="utf-8")
    source = read_source(page, "requirements", project / ".qa-agent" / "visuals")
    visual = source.images[0]
    assert (visual.width, visual.height) == (800, 5000)
    assert Path(visual.overview).is_file()
    assert 1 <= len(visual.tiles) < 4 and all(Path(tile).is_file() for tile in visual.tiles)
    assert any("切块" in note for note in source.notes)


def har(entries: list[dict]) -> dict:
    return {"log": {"version": "1.2", "entries": entries}}


def har_entry(method: str, url: str, *, body: str | None = None, response: str = "{}", headers=None) -> dict:
    request = {"method": method, "url": url, "headers": headers or [], "queryString": []}
    if body is not None:
        request["postData"] = {"mimeType": "application/json", "text": body}
    return {"request": request, "response": {"status": 200, "headers": [{"name": "Set-Cookie", "value": "sid=simulated-set-cookie"}],
                                             "content": {"mimeType": "application/json", "text": response}}}


def test_har_capture_becomes_redacted_interface_list(project):
    capture = project / "api" / "session.har"
    capture.write_text(json.dumps(har([
        har_entry("POST", "https://simulated.invalid/v5/order/settle?accessToken=simulated-query-token&page=1",
                  body=json.dumps({"orderId": 1, "token": "simulated-body-token"}),
                  response=json.dumps({"code": 0, "data": {"quoteToken": "simulated-response-token", "amount": 4}}),
                  headers=[{"name": "Authorization", "value": "Bearer simulated-auth"},
                           {"name": "Cookie", "value": "sid=simulated-cookie"},
                           {"name": "X-Sign", "value": "simulated-sign"},
                           {"name": "Content-Type", "value": "application/json"}]),
        har_entry("POST", "https://simulated.invalid/v5/order/settle", body="{}"),
        har_entry("GET", "https://simulated.invalid/static/app.js"),
        har_entry("GET", "https://simulated.invalid/v5/order/12345678/detail"),
    ])), encoding="utf-8")
    source = read_source(capture, "interfaces", project / ".qa-agent" / "visuals")
    assert source.status == "text"
    assert "POST /v5/order/settle" in source.text and "GET /v5/order/{id}/detail" in source.text
    assert "出现次数：2" in source.text and "跳过 1 条静态资源" in source.text
    assert "  - Content-Type: application/json" in source.text and "  - Cookie: ***REDACTED***" in source.text and "page=1" in source.text and '"amount": 4' in source.text
    assert "没有重放任何请求" in source.text
    for secret in ("simulated-query-token", "simulated-body-token", "simulated-response-token",
                   "simulated-auth", "simulated-cookie", "simulated-sign", "simulated-set-cookie"):
        assert secret not in source.text
    assert source.derived_files and Path(source.derived_files[0]).read_text(encoding="utf-8") == source.text


def test_charles_json_session_is_read(project):
    capture = project / "api" / "session.chlsj"
    capture.write_text(json.dumps([{
        "status": "COMPLETE", "method": "POST", "scheme": "https", "host": "simulated.invalid", "path": "/v4/coupon/query",
        "query": "userToken=simulated-user-token",
        "request": {"header": {"headers": [{"name": "Cookie", "value": "simulated-cookie"}]}, "mimeType": "application/json",
                    "body": {"text": base64.b64encode(b'{"couponId": "C-1"}').decode(), "encoding": "base64"}},
        "response": {"status": 200, "mimeType": "application/json", "body": {"text": '{"code": 0}'}},
    }]), encoding="utf-8")
    source = read_source(capture, "interfaces")
    assert "POST /v4/coupon/query" in source.text and '"couponId": "C-1"' in source.text
    assert "simulated-user-token" not in source.text and "simulated-cookie" not in source.text


@pytest.mark.parametrize("name, content", [("session.har", "{}"), ("session.chls", "binary")])
def test_unsupported_capture_formats_explain_how_to_export(project, name, content):
    capture = project / "api" / name
    capture.write_text(content, encoding="utf-8")
    source = read_source(capture, "interfaces")
    assert source.status == "unreadable" and any("Export Session" in note for note in source.notes)


def test_plain_json_is_not_treated_as_capture(project):
    path = project / "api" / "plain.json"
    path.write_text(json.dumps({"name": "simulated", "token": "simulated-json-token"}), encoding="utf-8")
    source = read_source(path, "interfaces")
    assert '"name": "simulated"' in source.text and "simulated-json-token" not in source.text


GOOD = """```gherkin
@REQ-SIM
Feature: 模拟功能
  @SCN-SIM-001 @api
  Scenario: 正常路径
    Given 前置条件
    When 用户操作
    Then 看到结果

  Rule: 规则
    @SCN-SIM-002 @e2e-pending
    Scenario: 规则内场景
      Given 前置条件
      Then 看到结果
```"""


def test_gherkin_check_counts_scenarios_and_scopes():
    assert check_gherkin(GOOD) == ["Gherkin 检查通过：1 个 Feature，2 个场景，@SCN 无重复；范围分布：@api 1，@e2e-pending 1。"]


@pytest.mark.parametrize("broken, expected", [
    (GOOD.replace("@SCN-SIM-002", "@SCN-SIM-001"), "@SCN 标签重复"),
    (GOOD.replace(" @e2e-pending", ""), "范围标签"),
    (GOOD.replace(" @e2e-pending", " @e2e-pending @api"), "范围标签"),
    (GOOD.replace("@SCN-SIM-002 ", ""), "@SCN-*"),
    (GOOD.replace("When 用户操作", "When 调用 POST /v5/order"), "接口"),
    (GOOD.replace("Then 看到结果", "Then 访问 https://simulated.invalid"), "URL"),
    (GOOD.replace("Feature:", "Featur:"), "无法解析"),
    ("no gherkin here", "没有 ```gherkin"),
])
def test_gherkin_check_rejects_broken_design(broken, expected):
    with pytest.raises(QAError, match=expected.replace("*", r"\*").replace("?", r"\?")):
        check_gherkin(broken)


def test_design_draft_records_check_summary_and_cli_checks_files(project, tmp_path):
    (project / "materials" / "req.md").write_text("# 模拟需求\n规则正文。\n", encoding="utf-8")
    config = load_config(project / "qa-agent.yaml")
    session = start_session(config, [TaskPlan(mode=Mode.DESIGN)])
    source = next(item for item in session.sources if item.group == "requirements")
    draft = Draft(requirement_id=session.requirement_id, round_number=1, source_fingerprint=session.source_fingerprint,
                  summary="Simulated design", details=GOOD, sources=[SourceRef(path=source.path, digest=source.digest)])
    record_draft(config, Mode.DESIGN, draft)
    task = current_session(config).tasks[0]
    assert task.checks and "2 个场景" in task.checks[0]
    assert "工具检查" in Path(publish_round(config).result_file).read_text(encoding="utf-8")
    file = tmp_path / "design.md"
    file.write_text(GOOD.replace("@SCN-SIM-002", "@SCN-SIM-001"), encoding="utf-8")
    result = CliRunner().invoke(main, ["check-gherkin", str(file)])
    assert result.exit_code != 0 and "重复" in result.output
    listing = CliRunner().invoke(main, ["--config", str(project / "qa-agent.yaml"), "visuals"])
    assert listing.exit_code == 0 and "没有需要看图" in listing.output
