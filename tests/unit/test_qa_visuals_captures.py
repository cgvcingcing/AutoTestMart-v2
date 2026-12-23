from __future__ import annotations

import base64
import json
from io import BytesIO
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


def test_har_redacts_json_multipart_xml_matrix_params_and_non_whitelist_headers(project):
    capture = project / "api" / "sensitive.har"
    multipart_body = (
        "--boundary123\r\n"
        'Content-Disposition: form-data; name="pwd"\r\n\r\n'
        "mp-pwd-secret\r\n"
        "--boundary123\r\n"
        'Content-Disposition: form-data; name="note"\r\n\r\n'
        "visible-note\r\n"
        "--boundary123--\r\n"
    )
    xml_body = '<req accessKey="xml-ak-secret"><sign>xml-sign-secret</sign><orderId>42</orderId></req>'
    capture.write_text(json.dumps(har([
        har_entry(
            "POST", "https://simulated.invalid/v5/order/12/detail;jsessionid=path-jsess-secret?ticket=q-ticket",
            body=json.dumps({
                "sign": "j-sign", "ticket": "j-ticket", "jwt": "j-jwt", "credential": "j-cred",
                "sessionKey": "j-skey", "authCode": "j-acode", "pwd": "j-pwd", "accessKey": "j-ak",
                "privateKey": "j-pk", "appKey": "j-appk", "signInDays": 5, "authorName": "李四",
            }),
            response=json.dumps({"code": 0, "data": {"sign": "resp-sign", "ok": True}}),
            headers=[
                {"name": "Content-Type", "value": "application/json"},
                {"name": "Accept", "value": "application/json"},
                {"name": "Referer", "value": "https://portal.invalid/page?ticket=ST-ref-secret"},
                {"name": "X-Access-Key", "value": "hdr-ak-secret"},
                {"name": "X-Custom-SSO", "value": "hdr-sso-secret"},
            ],
        ),
        {
            "request": {
                "method": "POST", "url": "https://simulated.invalid/v5/upload", "headers": [], "queryString": [],
                "postData": {"mimeType": "multipart/form-data; boundary=boundary123", "text": multipart_body},
            },
            "response": {"status": 200, "headers": [], "content": {"mimeType": "application/xml", "text": xml_body}},
        },
        har_entry("GET", "https://simulated.invalid/v5/order/-/summary"),
        None,
        {"request": "broken-entry"},
    ])), encoding="utf-8")

    source = read_source(capture, "interfaces", project / ".qa-agent" / "visuals")
    assert source.status == "text"
    assert "POST /v5/order/{id}/detail" in source.text
    assert "GET /v5/order/-/summary" in source.text
    assert "  - Content-Type: application/json" in source.text
    assert "  - Accept: application/json" in source.text
    assert "  - Referer: ***REDACTED***" in source.text
    assert "  - X-Custom-SSO: ***REDACTED***" in source.text
    assert '"signInDays": 5' in source.text and '"authorName": "李四"' in source.text
    assert "visible-note" in source.text and "<orderId>42</orderId>" in source.text
    assert any("跳过了 2 条格式异常" in note for note in source.notes)
    for secret in (
        "path-jsess-secret", "q-ticket", "j-sign", "j-ticket", "j-jwt", "j-cred", "j-skey", "j-acode",
        "j-pwd", "j-ak", "j-pk", "j-appk", "resp-sign", "ST-ref-secret", "hdr-ak-secret",
        "hdr-sso-secret", "mp-pwd-secret", "xml-ak-secret", "xml-sign-secret",
    ):
        assert secret not in source.text


def test_gbk_capture_body_and_local_html_image_export(project):
    gbk_bytes = '{"msg": "中文成功"}'.encode("gb18030")
    capture = project / "api" / "gbk.har"
    capture.write_text(json.dumps(har([{
        "request": {"method": "GET", "url": "https://simulated.invalid/v1/gbk", "headers": [], "queryString": []},
        "response": {
            "status": 200, "headers": [],
            "content": {"mimeType": "application/json; charset=gb18030", "encoding": "base64", "text": base64.b64encode(gbk_bytes).decode()},
        },
    }])), encoding="utf-8")
    source = read_source(capture, "interfaces")
    assert "中文成功" in source.text

    local_img = project / "materials" / "local.png"
    local_img.write_bytes(PNG)
    page = project / "materials" / "with-local.html"
    page.write_text('<article><p>本地图</p><img src="local.png" alt="局部图"></article>', encoding="utf-8")
    assets = project / ".qa-agent" / "visuals"
    html_source = read_source(page, "requirements", assets)
    assert len(html_source.visuals) == 1
    assert Path(html_source.visuals[0]).is_relative_to(assets)


def test_transparent_and_sparse_large_images_tile_safely(project):
    Image = pytest.importorskip("PIL.Image")
    transparent = Image.new("RGBA", (800, 2200), (0, 0, 0, 0))
    for y in range(100, 400):
        for x in range(100, 500):
            transparent.putpixel((x, y), (20, 20, 20, 255))
    buf = BytesIO()
    transparent.save(buf, "PNG")
    img_path = project / "materials" / "transparent.png"
    img_path.write_bytes(buf.getvalue())
    source = read_source(img_path, "requirements", project / ".qa-agent" / "visuals")
    overview = Image.open(source.images[0].overview)
    assert overview.getpixel((0, 0)) == (255, 255, 255)

    sparse = Image.new("RGB", (800, 2200), "white")
    sparse.putpixel((10, 10), (0, 0, 0))
    sparse_path = project / "materials" / "sparse.png"
    sparse.save(sparse_path, "PNG")
    sparse_source = read_source(sparse_path, "requirements", project / ".qa-agent" / "visuals")
    assert len(sparse_source.images[0].tiles) >= 2
    assert any("稀疏" in note for note in sparse_source.notes)


def test_gherkin_check_handles_docstring_tilde_fence_leaks_and_null_json(tmp_path):
    with_docstring = '''~~~gherkin
Feature: 含文档字符串的场景
  @SCN-DOC-001 @api
  Scenario: 正常提交文本说明
    Given 业务规则说明如下
      ```
      满 100 减 10
      ```
    Then 保存成功

  @SCN-DOC-002 @api
  Scenario: 第二个场景也会被检查
    Given 条件
    Then 结果
~~~'''
    assert "2 个场景" in check_gherkin(with_docstring)[0]

    broken_after_docstring = with_docstring.replace("@SCN-DOC-002", "@SCN-DOC-001")
    with pytest.raises(QAError, match="重复"):
        check_gherkin(broken_after_docstring)

    for bad, expected in (
        ("```gherkin\nFeature: 空特性\n```", "没有场景"),
        (GOOD.replace("When 用户操作", "When 调用/api/coupon/query接口"), "接口路径"),
        (GOOD.replace("When 用户操作", "When post /order/settle"), "HTTP 方法与路径"),
        (GOOD.replace("Then 看到结果", "Then 校验 $['data']"), "JSONPath"),
        (GOOD.replace("Then 看到结果", "Then 记录 operation_id"), "operationId"),
    ):
        with pytest.raises(QAError, match=expected):
            check_gherkin(bad)

    null_json = tmp_path / "null-details.json"
    null_json.write_text(json.dumps({"details": None}), encoding="utf-8")
    result = CliRunner().invoke(main, ["check-gherkin", str(null_json)])
    assert result.exit_code != 0 and "details" in result.output and "Traceback" not in result.output
