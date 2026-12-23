from __future__ import annotations

import json
from pathlib import Path
from zipfile import ZipFile

import pytest
import yaml
from click.testing import CliRunner

from bdd_framework.qa.cli import main
from bdd_framework.qa.config import PathConfig, QAError, load_config
from bdd_framework.qa.inputs import collect_inputs, read_source
from bdd_framework.qa.models import Draft, Mode, Question, SourceRef, TaskPlan
from bdd_framework.qa.service import (
    current_session,
    publish_round,
    receive_feedback,
    record_draft,
    refresh_session,
    start_session,
    stop_session,
)


@pytest.fixture
def qa_project(tmp_path):
    project = tmp_path / "simulated-project"
    project.mkdir()
    (project / "requirement.md").write_text("# Simulated requirement\nA local fixture for testing feedback only.\n", encoding="utf-8")
    (project / "samples.csv").write_text("item_code,quantity\nSIM-A,2\nSIM-B,3\n", encoding="utf-8")
    (project / "qa-agent.yaml").write_text(yaml.safe_dump({
        "requirements": "requirement.md", "interfaces": "", "samples": "samples.csv", "output_dir": "results",
    }), encoding="utf-8")
    return load_config(project / "qa-agent.yaml")


DESIGN_DETAILS = """Simulated design draft.

```gherkin
Feature: Simulated feature
  @SCN-SIM-001 @api
  Scenario: Simulated scenario
    Given a simulated precondition
    When the simulated action happens
    Then the simulated outcome is visible
```
"""


def begin(config, *modes):
    return start_session(config, [TaskPlan(mode=mode) for mode in modes or (Mode.REVIEW, Mode.DATA, Mode.REPORT)])


def submit(config, mode=Mode.REVIEW, *, summary="Read the simulated material.", questions=None):
    session = current_session(config)
    group = "requirements" if mode in {Mode.REVIEW, Mode.DESIGN} else "samples" if mode == Mode.DATA else "interfaces"
    source = next(source for source in session.sources if source.group == group)
    draft = Draft(requirement_id=session.requirement_id, round_number=session.round_number,
                  source_fingerprint=session.source_fingerprint, summary=summary,
                  details=DESIGN_DETAILS if mode == Mode.DESIGN else "Simulated draft; no real business acceptance.",
                  questions=questions or [], sources=[SourceRef(path=source.path, digest=source.digest)])
    return record_draft(config, mode, draft)


def test_config_resolves_relative_paths_from_config_not_cwd(qa_project, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    loaded = load_config(qa_project.path)
    assert loaded.inputs["requirements"] == qa_project.path.parent / "requirement.md"
    assert loaded.inputs["interfaces"] is None
    assert loaded.output_dir == qa_project.path.parent / "results"
    assert not loaded.project_dir.exists()


def test_default_output_is_downloads(qa_project):
    qa_project.path.write_text("requirements: requirement.md\n", encoding="utf-8")
    assert load_config(qa_project.path).output_dir == Path.home() / "Downloads"


@pytest.mark.parametrize("content", ["[]", "false", "requirements: []", "requirements: requirement.md\nextra: simulated-secret-value"])
def test_config_rejects_bad_shape_without_echoing_values(qa_project, content):
    qa_project.path.write_text(content, encoding="utf-8")
    with pytest.raises(QAError) as captured:
        load_config(qa_project.path)
    assert "simulated-secret-value" not in str(captured.value)


def test_config_requires_an_input_and_external_paths(qa_project):
    qa_project.path.write_text("requirements: ''\n", encoding="utf-8")
    with pytest.raises(QAError, match="至少填写"):
        load_config(qa_project.path)
    root = Path(__file__).resolve().parents[2]
    qa_project.path.write_text(yaml.safe_dump({"requirements": str(root / "README.md")}), encoding="utf-8")
    with pytest.raises(QAError, match="仓库之外"):
        load_config(qa_project.path)


def test_output_directory_cannot_be_inside_materials(qa_project):
    qa_project.path.write_text(yaml.safe_dump({"requirements": str(qa_project.path.parent), "output_dir": "nested-results"}), encoding="utf-8")
    with pytest.raises(QAError, match="重复当成输入"):
        load_config(qa_project.path)


def test_config_schema_describes_only_user_paths():
    assert set(PathConfig.model_json_schema()["properties"]) == {
        "requirements",
        "interfaces",
        "samples",
        "output_dir",
        "executors",
    }


def test_external_boundary_also_applies_when_code_is_installed_as_a_wheel(qa_project, monkeypatch, tmp_path):
    import bdd_framework.qa.config as config_module
    monkeypatch.setattr(config_module, "__file__", str(tmp_path / "installed" / "bdd_framework" / "qa" / "config.py"))
    root = Path(__file__).resolve().parents[2]
    with pytest.raises(QAError, match="仓库之外"):
        config_module.require_external(root / "README.md")
    with pytest.raises(QAError, match="仓库之外"):
        config_module.require_external(root)
    config_module.require_external(qa_project.path)


def test_project_record_symlink_cannot_escape_project(qa_project, tmp_path):
    (qa_project.path.parent / ".qa-agent").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(QAError, match="目录链接"):
        begin(qa_project)


def test_start_and_status_do_not_create_another_round(qa_project):
    session = begin(qa_project)
    assert begin(qa_project).session_id == session.session_id
    state = qa_project.project_dir / "requirements" / session.requirement_id / "state.json"
    before = state.read_bytes(), state.stat().st_mtime_ns
    assert current_session(qa_project).round_number == 1
    assert (state.read_bytes(), state.stat().st_mtime_ns) == before


def test_task_selection_can_change_after_feedback_without_switching_requirement(qa_project):
    first = begin(qa_project, Mode.REVIEW)
    submit(qa_project)
    publish_round(qa_project)
    with pytest.raises(QAError, match="已发布"):
        begin(qa_project, Mode.REVIEW, Mode.DATA)
    receive_feedback(qa_project, note="Add a sample preview to the next round.", affected_modes=[])
    second = begin(qa_project, Mode.REVIEW, Mode.DATA)
    assert second.requirement_id == first.requirement_id
    assert second.round_number == 2
    assert {task.mode: task.status for task in second.tasks} == {Mode.REVIEW: "drafted", Mode.DATA: "pending"}


def test_changed_task_dependencies_invalidate_previously_completed_draft(qa_project):
    begin(qa_project, Mode.REVIEW, Mode.DESIGN, Mode.DATA)
    submit(qa_project)
    submit(qa_project, Mode.DESIGN)
    submit(qa_project, Mode.DATA)
    session = start_session(qa_project, [TaskPlan(mode=Mode.REVIEW), TaskPlan(mode=Mode.DESIGN, depends_on=[Mode.REVIEW]), TaskPlan(mode=Mode.DATA)])
    assert {task.mode: task.status for task in session.tasks} == {Mode.REVIEW: "drafted", Mode.DESIGN: "pending", Mode.DATA: "drafted"}


def test_no_material_for_one_task_does_not_block_other_tasks(qa_project):
    session = begin(qa_project, Mode.API, Mode.REVIEW, Mode.REPORT)
    assert next(task for task in session.tasks if task.mode == Mode.API).status == "skipped"
    submit(qa_project)
    published = publish_round(qa_project)
    text = Path(published.result_file).read_text(encoding="utf-8")
    assert "接口检查 · 本轮跳过" in text
    assert "需求审阅 · 已整理" in text
    assert "未调用真实接口" in text
    questions = Path(published.review_file).read_text(encoding="utf-8")
    assert "Export Session" in questions and "Cookie" in questions


def test_pending_tasks_are_skipped_instead_of_passed(qa_project):
    begin(qa_project)
    published = publish_round(qa_project)
    assert all(task.status in {"drafted", "skipped"} for task in published.tasks)
    assert next(task for task in published.tasks if task.mode == Mode.REVIEW).status == "skipped"


def test_drafts_are_scoped_to_requirement_round_and_sources(qa_project):
    session = begin(qa_project)
    source = session.sources[0]
    draft = Draft(requirement_id="req-" + "0" * 16, round_number=1, source_fingerprint=session.source_fingerprint,
                  summary="Simulated draft", sources=[SourceRef(path=source.path, digest=source.digest)])
    with pytest.raises(QAError, match="其他需求"):
        record_draft(qa_project, Mode.REVIEW, draft)
    draft.requirement_id = session.requirement_id
    draft.sources[0].digest = "outdated"
    with pytest.raises(QAError, match="版本不一致"):
        record_draft(qa_project, Mode.REVIEW, draft)
    draft.sources = []
    with pytest.raises(QAError, match="实际阅读"):
        record_draft(qa_project, Mode.REVIEW, draft)


def test_dependency_order_and_blocking_preserve_independent_data_task(qa_project):
    session = start_session(qa_project, [TaskPlan(mode=Mode.DESIGN, depends_on=[Mode.REVIEW]), TaskPlan(mode=Mode.DATA), TaskPlan(mode=Mode.REVIEW)])
    assert [task.mode for task in session.tasks].index(Mode.REVIEW) < [task.mode for task in session.tasks].index(Mode.DESIGN)
    with pytest.raises(QAError, match="依赖的草稿"):
        submit(qa_project, Mode.DESIGN)
    submit(qa_project, Mode.DATA)
    submit(qa_project, Mode.REVIEW)
    submit(qa_project, Mode.DESIGN)
    assert all(task.status == "drafted" for task in current_session(qa_project).tasks)


@pytest.mark.parametrize("plans", [
    [TaskPlan(mode=Mode.REVIEW), TaskPlan(mode=Mode.REVIEW)],
    [TaskPlan(mode=Mode.DESIGN, depends_on=[Mode.REVIEW])],
    [TaskPlan(mode=Mode.DESIGN, depends_on=[Mode.REVIEW]), TaskPlan(mode=Mode.REVIEW, depends_on=[Mode.DESIGN])],
])
def test_invalid_plans_do_not_initialize_project(qa_project, plans):
    with pytest.raises(QAError):
        start_session(qa_project, plans)
    assert not qa_project.project_dir.exists()


def test_full_document_feedback_and_diff_survive_to_next_round(qa_project):
    begin(qa_project)
    submit(qa_project, questions=[Question(question="Simulated field meaning?", materials=["A simulated field description."])])
    first = publish_round(qa_project)
    review_path = Path(first.review_file)
    original = review_path.read_text(encoding="utf-8")
    edited = original.replace("你的批注：", "The simulated field is an external item identifier.", 1) + "\nAnother unstructured comment: keep the draft shorter.\n"
    review_path.write_text(edited, encoding="utf-8")
    second = receive_feedback(qa_project)
    assert second.phase == "working" and second.round_number == 2
    assert second.feedback[0].text == edited
    assert "Another unstructured comment" in second.feedback[0].diff
    assert (qa_project.project_dir / "requirements" / first.requirement_id / "rounds" / "0001" / "questions.md").read_text(encoding="utf-8") == original
    assert Path(first.result_file).exists()
    submit(qa_project, summary="Revised simulated draft.")
    final = publish_round(qa_project)
    assert final.result_file != first.result_file
    assert "Revised simulated draft." in Path(final.result_file).read_text(encoding="utf-8")
    assert Path(first.result_file).exists()


def test_silence_and_wrong_round_feedback_cannot_advance(qa_project):
    begin(qa_project)
    first = publish_round(qa_project)
    with pytest.raises(QAError, match="还没有新增批注"):
        receive_feedback(qa_project)
    assert current_session(qa_project).round_number == 1
    receive_feedback(qa_project, note="Human feedback for simulated fixture.")
    publish_round(qa_project)
    with pytest.raises(QAError, match="其他任务或版本"):
        receive_feedback(qa_project, path=Path(first.review_file))
    assert current_session(qa_project).round_number == 2


def test_selective_feedback_preserves_unaffected_draft(qa_project):
    begin(qa_project)
    submit(qa_project)
    submit(qa_project, Mode.DATA)
    publish_round(qa_project)
    second = receive_feedback(qa_project, note="Only revise the requirement review.", affected_modes=[Mode.REVIEW])
    data = next(task for task in second.tasks if task.mode == Mode.DATA)
    assert data.status == "drafted" and data.origin_round == 1
    assert next(task for task in second.tasks if task.mode == Mode.REVIEW).status == "pending"


def test_source_changes_invalidate_affected_tasks_and_dependents_only(qa_project):
    start_session(qa_project, [TaskPlan(mode=Mode.REVIEW), TaskPlan(mode=Mode.DESIGN, depends_on=[Mode.REVIEW]), TaskPlan(mode=Mode.DATA)])
    submit(qa_project)
    submit(qa_project, Mode.DESIGN)
    submit(qa_project, Mode.DATA)
    (qa_project.path.parent / "requirement.md").write_text("# Revised simulated requirement\n", encoding="utf-8")
    with pytest.raises(QAError, match="资料已经变化"):
        publish_round(qa_project)
    changed = refresh_session(qa_project)
    assert {task.mode: task.status for task in changed.tasks} == {Mode.REVIEW: "pending", Mode.DESIGN: "pending", Mode.DATA: "drafted"}


def test_upstream_draft_revision_invalidates_dependent_draft(qa_project):
    start_session(qa_project, [TaskPlan(mode=Mode.REVIEW), TaskPlan(mode=Mode.DESIGN, depends_on=[Mode.REVIEW]), TaskPlan(mode=Mode.DATA)])
    submit(qa_project)
    submit(qa_project, Mode.DESIGN)
    submit(qa_project, Mode.DATA)
    submit(qa_project, summary="Changed interpretation of simulated material.")
    assert {task.mode: task.status for task in current_session(qa_project).tasks} == {Mode.REVIEW: "drafted", Mode.DESIGN: "pending", Mode.DATA: "drafted"}


def test_publish_retry_recovers_partial_export_without_losing_old_round(qa_project, monkeypatch):
    import bdd_framework.qa.service as service

    begin(qa_project)
    first = publish_round(qa_project)
    old_result = Path(first.result_file).read_bytes()
    receive_feedback(qa_project, note="Simulated revision.")
    real_export = service._export_new

    def fail_questions(path, content):
        if path.name.startswith("待确认问题"):
            raise OSError("simulated export failure")
        real_export(path, content)

    monkeypatch.setattr(service, "_export_new", fail_questions)
    with pytest.raises(OSError):
        publish_round(qa_project)
    assert current_session(qa_project).phase == "publishing"
    monkeypatch.setattr(service, "_export_new", real_export)
    recovered = publish_round(qa_project)
    assert recovered.phase == "awaiting_feedback"
    assert Path(recovered.result_file).exists() and Path(recovered.review_file).exists()
    assert Path(first.result_file).read_bytes() == old_result


def test_same_named_output_is_not_overwritten(qa_project):
    session = begin(qa_project)
    qa_project.output_dir.mkdir()
    collision = qa_project.output_dir / f"任务结果-{session.requirement_id}-第1版.md"
    collision.write_text("Keep this user file.", encoding="utf-8")
    with pytest.raises(QAError, match="已有其他内容"):
        publish_round(qa_project)
    assert collision.read_text(encoding="utf-8") == "Keep this user file."
    assert current_session(qa_project).phase == "publishing"


def test_stop_preserves_current_and_published_versions(qa_project):
    first = begin(qa_project)
    published = publish_round(qa_project)
    stopped = stop_session(qa_project, "Human stops the simulated task.")
    assert stopped.phase == "stopped"
    assert Path(published.result_file).exists()
    second = begin(qa_project)
    assert second.requirement_id != first.requirement_id
    assert (qa_project.project_dir / "requirements" / first.requirement_id / "state.json").exists()


def test_switching_active_requirement_is_rejected(qa_project):
    begin(qa_project)
    (qa_project.path.parent / "other.md").write_text("Another simulated requirement.", encoding="utf-8")
    content = yaml.safe_load(qa_project.path.read_text(encoding="utf-8"))
    content["requirements"] = "other.md"
    qa_project.path.write_text(yaml.safe_dump(content), encoding="utf-8")
    with pytest.raises(QAError, match="切换资料"):
        begin(load_config(qa_project.path))


def test_tokens_are_redacted_in_input_drafts_feedback_and_public_files(qa_project):
    (qa_project.path.parent / "requirement.md").write_text("# Simulated\nAuthorization: Bearer simulated-input-secret\n", encoding="utf-8")
    begin(qa_project)
    submit(qa_project, summary="token: simulated-draft-secret")
    published = publish_round(qa_project)
    result = Path(published.result_file).read_text(encoding="utf-8")
    assert "simulated-draft-secret" not in result
    receive_feedback(qa_project, note="token: simulated-feedback-secret")
    state_text = (qa_project.project_dir / "requirements" / published.requirement_id / "state.json").read_text(encoding="utf-8")
    for value in ("simulated-input-secret", "simulated-draft-secret", "simulated-feedback-secret"):
        assert value not in state_text


def test_html_reader_ignores_active_content_and_external_assets(qa_project, monkeypatch):
    import urllib.request
    path = qa_project.path.parent / "simulated.html"
    path.write_text('<h1>Simulated heading</h1><script>SECRET_ACTIVE_CODE</script><img src="https://example.invalid/never-fetch.png"><p>Visible content.</p>', encoding="utf-8")
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("must not fetch assets"))
    source = read_source(path, "requirements")
    assert source.status == "text" and "Visible content" in source.text
    assert "SECRET_ACTIVE_CODE" not in source.text and not source.visuals
    assert source.notes


def test_curl_is_only_read_and_credentials_are_redacted(qa_project):
    path = qa_project.path.parent / "simulated.curl"
    path.write_text("curl 'https://example.invalid/items?token=simulated-query-secret' -H 'Authorization: Bearer simulated-header-secret' -u 'simulated-user:simulated-password' -b 'session=simulated-cookie-secret'", encoding="utf-8")
    source = read_source(path, "interfaces")
    assert source.status == "text"
    for value in ("simulated-query-secret", "simulated-header-secret", "simulated-password", "simulated-cookie-secret"):
        assert value not in source.text


def test_nested_json_curl_credentials_are_also_redacted(qa_project):
    path = qa_project.path.parent / "simulated-curl.json"
    path.write_text(json.dumps({"example": "curl https://example.invalid -u 'user:simulated-nested-secret'"}), encoding="utf-8")
    assert "simulated-nested-secret" not in read_source(path, "interfaces").text


def test_csv_and_excel_redact_values_using_column_names(qa_project):
    path = qa_project.path.parent / "simulated-secrets.csv"
    path.write_text("item_code,accessToken\nSIM-A,simulated-csv-secret\n", encoding="utf-8")
    assert "simulated-csv-secret" not in read_source(path, "samples").text
    from openpyxl import Workbook
    workbook = Workbook()
    workbook.active.append(["item_code", "password"])
    workbook.active.append(["SIM-A", "simulated-excel-secret"])
    excel = path.with_suffix(".xlsx")
    workbook.save(excel)
    assert "simulated-excel-secret" not in read_source(excel, "samples").text


def test_empty_and_corrupt_files_are_not_claimed_read(qa_project):
    empty = qa_project.path.parent / "empty.md"
    empty.write_text("", encoding="utf-8")
    assert read_source(empty, "requirements").status == "unreadable"
    broken = empty.with_suffix(".docx")
    broken.write_bytes(b"This is not a Word document.")
    assert read_source(broken, "requirements").status == "unreadable"


def test_word_reader_preserves_paragraph_runs_and_flags_embedded_images(qa_project):
    path = qa_project.path.parent / "simulated.docx"
    with ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Simulated </w:t></w:r><w:r><w:t>requirement fixture.</w:t></w:r></w:p></w:body></w:document>')
        archive.writestr("word/media/simulated.png", b"simulated embedded image reference")
    source = read_source(path, "requirements")
    assert source.text == "Simulated requirement fixture."
    assert source.visuals == [str(path)] and source.notes


def test_text_pdf_and_scanned_pdf_have_distinct_reading_states(qa_project):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    path = qa_project.path.parent / "simulated.pdf"
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 100 Td (Simulated PDF fixture only.) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(path)
    source = read_source(path, "requirements")
    assert source.status == "text" and "Simulated PDF fixture only." in source.text
    blank = PdfWriter()
    blank.add_blank_page(width=200, height=200)
    blank.write(path)
    scanned = read_source(path, "requirements")
    assert scanned.status == "native" and scanned.visuals == [str(path)]
    assert any("不能据此判断" in note for note in scanned.notes)


def test_missing_optional_parser_reports_skip_instead_of_failing_other_inputs(qa_project, monkeypatch):
    import sys
    path = qa_project.path.parent / "unavailable.pdf"
    path.write_bytes(b"simulated PDF fixture")
    monkeypatch.setitem(sys.modules, "pypdf", None)
    source = read_source(path, "requirements")
    assert source.status == "unreadable" and "documents" in source.notes[0]
    assert read_source(qa_project.path.parent / "requirement.md", "requirements").status == "text"


@pytest.mark.parametrize("suffix,content", [
    (".json", '{"item_code": "SIM-A", "token": "simulated-structured-secret"}'),
    (".yaml", "item_code: SIM-A\ntoken: simulated-structured-secret\n"),
    (".tsv", "item_code\tpassword\nSIM-A\tsimulated-structured-secret\n"),
])
def test_structured_format_preview_keeps_fields_and_masks_secrets(qa_project, suffix, content):
    path = qa_project.path.parent / ("simulated" + suffix)
    path.write_text(content, encoding="utf-8")
    source = read_source(path, "samples")
    assert source.status == "text" and "SIM-A" in source.text
    assert "simulated-structured-secret" not in source.text


def test_sample_preview_does_not_claim_to_contain_all_rows(qa_project):
    path = qa_project.path.parent / "larger-sample.csv"
    path.write_text("item_code,quantity\n" + "\n".join(f"SIM-{number},1" for number in range(12)), encoding="utf-8")
    source = read_source(path, "samples")
    assert len(json.loads(source.text)["rows"]) == 10
    assert any("12 行数据" in note for note in source.notes)
    assert any("不能据此声明全部" in note for note in source.notes)


def test_excel_formula_is_read_as_text_without_execution(qa_project):
    from openpyxl import Workbook
    path = qa_project.path.parent / "simulated.xlsm"
    workbook = Workbook()
    workbook.active.append(["item_code", "value"])
    workbook.active.append(["SIM-A", '=HYPERLINK("https://example.invalid/never-fetch")'])
    workbook.save(path)
    source = read_source(path, "samples")
    assert source.status == "text" and "HYPERLINK" in source.text
    assert any("不执行公式或宏" in note for note in source.notes)


def test_native_parser_error_and_file_size_limit_leave_material_unreadable(qa_project, monkeypatch):
    import bdd_framework.qa.inputs as inputs
    old_excel = qa_project.path.parent / "broken.xls"
    old_excel.write_bytes(b"simulated invalid old-format workbook")
    assert read_source(old_excel, "samples").status == "unreadable"
    monkeypatch.setattr(inputs, "MAX_BYTES", 10)
    assert read_source(qa_project.path.parent / "requirement.md", "requirements").status == "unreadable"


def test_image_requires_explicit_visual_reading_before_draft(qa_project):
    image = qa_project.path.parent / "simulated.png"
    image.write_bytes(b"simulated image bytes used only to test the state boundary")
    qa_project.path.write_text(yaml.safe_dump({"requirements": str(image), "output_dir": "results"}), encoding="utf-8")
    config = load_config(qa_project.path)
    session = begin(config, Mode.REVIEW)
    source = session.sources[0]
    assert source.status == "native"
    draft = Draft(requirement_id=session.requirement_id, round_number=1, source_fingerprint=session.source_fingerprint,
                  summary="A simulated visual draft", sources=[SourceRef(path=source.path, digest=source.digest)])
    with pytest.raises(QAError, match="还未声明逐张阅读"):
        record_draft(config, Mode.REVIEW, draft)


def test_local_html_image_changes_invalidate_material_version(qa_project):
    image = qa_project.path.parent / "simulated.png"
    image.write_bytes(b"simulated visual version one")
    page = image.with_suffix(".html")
    page.write_text('<h1>Simulated</h1><img src="simulated.png">', encoding="utf-8")
    before = read_source(page, "requirements")
    image.write_bytes(b"simulated visual version two")
    after = read_source(page, "requirements")
    assert before.digest != after.digest


def test_directory_reader_ignores_internal_records_and_escaped_symlinks(qa_project, tmp_path):
    directory = qa_project.path.parent / "materials"
    directory.mkdir()
    (directory / "one.md").write_text("Simulated visible input", encoding="utf-8")
    hidden = directory / ".qa-agent"
    hidden.mkdir()
    (hidden / "private.md").write_text("Ignore internal state", encoding="utf-8")
    outside = tmp_path / "outside.md"
    outside.write_text("Do not read escaped input", encoding="utf-8")
    (directory / "escape.md").symlink_to(outside)
    qa_project.path.write_text(yaml.safe_dump({"requirements": str(directory), "output_dir": "results"}), encoding="utf-8")
    sources, _, _ = collect_inputs(load_config(qa_project.path))
    assert [Path(source.path).name for source in sources] == ["one.md"]


def test_cli_handles_complete_two_round_flow_and_status_is_read_only(qa_project):
    runner = CliRunner()
    prefix = ["--config", str(qa_project.path)]
    started = runner.invoke(main, prefix + ["start", "--mode", "review", "--json-output"])
    assert started.exit_code == 0, started.output
    payload = json.loads(started.output)
    source = payload["sources"][0]
    draft = {"requirement_id": payload["requirement_id"], "round_number": 1,
             "source_fingerprint": payload["source_fingerprint"], "summary": "CLI simulated draft",
             "sources": [{"path": source["path"], "digest": source["digest"]}]}
    path = qa_project.path.parent / "draft.json"
    path.write_text(json.dumps(draft), encoding="utf-8")
    recorded = runner.invoke(main, prefix + ["record", "--mode", "review", str(path)])
    assert recorded.exit_code == 0, recorded.output
    published = runner.invoke(main, prefix + ["publish", "--json-output"])
    assert published.exit_code == 0, published.output
    state = qa_project.project_dir / "requirements" / payload["requirement_id"] / "state.json"
    before = state.read_bytes(), state.stat().st_mtime_ns
    assert runner.invoke(main, prefix + ["status"]).exit_code == 0
    assert (state.read_bytes(), state.stat().st_mtime_ns) == before
    feedback = runner.invoke(main, prefix + ["feedback", "--note", "Explicit human feedback for simulated fixture.", "--json-output"])
    assert feedback.exit_code == 0 and json.loads(feedback.output)["round_number"] == 2
    assert runner.invoke(main, prefix + ["stop"]).exit_code == 0


def test_cli_help_and_schema_do_not_require_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    for command in ([], ["status"], ["record"], ["feedback"]):
        assert runner.invoke(main, command + ["--help"]).exit_code == 0
    schema = runner.invoke(main, ["draft-schema"])
    assert schema.exit_code == 0 and "source_fingerprint" in json.loads(schema.output)["properties"]
    missing = runner.invoke(main, ["status"])
    assert missing.exit_code != 0 and "仓库外" in missing.output
    assert not (tmp_path / ".qa-agent").exists()


def test_uninitialized_status_does_not_write(qa_project):
    result = CliRunner().invoke(main, ["--config", str(qa_project.path), "status"])
    assert result.exit_code != 0
    assert not qa_project.project_dir.exists()


def test_supplementing_missing_requirements_continues_same_session(tmp_path):
    project = tmp_path / "supplement-project"
    project.mkdir()
    (project / "api.txt").write_text("POST /v1/orders\n", encoding="utf-8")
    config_path = project / "qa-agent.yaml"
    config_path.write_text(yaml.safe_dump({"interfaces": "api.txt", "output_dir": "results"}), encoding="utf-8")

    first = start_session(load_config(config_path), [TaskPlan(mode=Mode.REVIEW), TaskPlan(mode=Mode.API), TaskPlan(mode=Mode.REPORT)])
    assert next(task for task in first.tasks if task.mode == Mode.REVIEW).status == "skipped"
    publish_round(load_config(config_path))

    (project / "req.md").write_text("# 新增需求\n规则一。\n", encoding="utf-8")
    config_path.write_text(yaml.safe_dump({"requirements": "req.md", "interfaces": "api.txt", "output_dir": "results"}), encoding="utf-8")

    second = receive_feedback(load_config(config_path), note="已补充需求文档。")
    assert second.requirement_id == first.requirement_id
    assert second.round_number == 2
    assert next(task for task in second.tasks if task.mode == Mode.REVIEW).status == "pending"
    assert any(Path(source.path).name == "req.md" for source in second.sources)


def test_moved_project_directory_and_stopped_session_other_config_recover(tmp_path):
    import shutil
    project = tmp_path / "origin-project"
    project.mkdir()
    (project / "req.md").write_text("# 搬家测试\n规则正文。\n", encoding="utf-8")
    config_path = project / "qa-agent.yaml"
    config_path.write_text(yaml.safe_dump({"requirements": "req.md", "output_dir": "results"}), encoding="utf-8")
    first = start_session(load_config(config_path), [TaskPlan(mode=Mode.REVIEW), TaskPlan(mode=Mode.REPORT)])
    publish_round(load_config(config_path))

    moved = tmp_path / "moved-project"
    shutil.move(str(project), str(moved))
    moved_config = load_config(moved / "qa-agent.yaml")
    assert current_session(moved_config).session_id == first.session_id
    second = receive_feedback(moved_config, note="搬家后继续批注。")
    assert second.round_number == 2 and second.config_path == str(moved_config.path)

    stop_session(moved_config, "结束当前需求")
    other_config_path = moved / "second.yaml"
    other_config_path.write_text(yaml.safe_dump({"requirements": "req.md", "output_dir": "results"}), encoding="utf-8")
    restarted = start_session(load_config(other_config_path), [TaskPlan(mode=Mode.REVIEW)])
    assert restarted.requirement_id != first.requirement_id


def test_reordering_depends_on_and_unchanged_refresh_preserve_drafts(qa_project):
    start_session(qa_project, [TaskPlan(mode=Mode.REVIEW), TaskPlan(mode=Mode.DATA), TaskPlan(mode=Mode.DESIGN, depends_on=[Mode.REVIEW, Mode.DATA]), TaskPlan(mode=Mode.REPORT)])
    submit(qa_project, Mode.REVIEW)
    submit(qa_project, Mode.DATA)
    submit(qa_project, Mode.DESIGN)
    session = current_session(qa_project)
    report_draft = Draft(requirement_id=session.requirement_id, round_number=1, source_fingerprint=session.source_fingerprint, summary="自定义汇报总结")
    record_draft(qa_project, Mode.REPORT, report_draft)

    same = start_session(qa_project, [TaskPlan(mode=Mode.DATA), TaskPlan(mode=Mode.REVIEW), TaskPlan(mode=Mode.DESIGN, depends_on=[Mode.DATA, Mode.REVIEW]), TaskPlan(mode=Mode.REPORT)])
    assert next(task for task in same.tasks if task.mode == Mode.DESIGN).status == "drafted"

    refreshed = refresh_session(qa_project)
    assert next(task for task in refreshed.tasks if task.mode == Mode.REPORT).summary == "自定义汇报总结"


def test_upstream_draft_preserves_downstream_missing_material_question(tmp_path):
    project = tmp_path / "missing-sample"
    project.mkdir()
    (project / "req.md").write_text("# 需求\n规则正文。\n", encoding="utf-8")
    config_path = project / "qa-agent.yaml"
    config_path.write_text(yaml.safe_dump({"requirements": "req.md", "output_dir": "results"}), encoding="utf-8")
    config = load_config(config_path)

    start_session(config, [TaskPlan(mode=Mode.REVIEW), TaskPlan(mode=Mode.DATA, depends_on=[Mode.REVIEW]), TaskPlan(mode=Mode.REPORT)])
    submit(config, Mode.REVIEW)
    data_task = next(task for task in current_session(config).tasks if task.mode == Mode.DATA)
    assert data_task.status == "skipped"
    assert any("数据样本" in q.question for q in data_task.questions)


def test_group_wide_visual_review_cannot_be_bypassed_by_citing_text_only(tmp_path):
    project = tmp_path / "visual-group"
    (project / "reqs").mkdir(parents=True)
    (project / "reqs" / "a.png").write_bytes(b"\x89PNG\r\n\x1a\nfake-image")
    (project / "reqs" / "b.md").write_text("# 纯文字补充\n", encoding="utf-8")
    config_path = project / "qa-agent.yaml"
    config_path.write_text(yaml.safe_dump({"requirements": "reqs", "output_dir": "results"}), encoding="utf-8")
    config = load_config(config_path)

    session = start_session(config, [TaskPlan(mode=Mode.REVIEW)])
    text_source = next(source for source in session.sources if Path(source.path).name == "b.md")
    draft = Draft(
        requirement_id=session.requirement_id, round_number=1, source_fingerprint=session.source_fingerprint,
        summary="只读了文字", sources=[SourceRef(path=text_source.path, digest=text_source.digest)],
    )
    with pytest.raises(QAError, match="a.png"):
        record_draft(config, Mode.REVIEW, draft)


def test_dot_input_excludes_config_file_and_interrupted_publish_recovers(tmp_path):
    project = tmp_path / "dot-project"
    project.mkdir()
    (project / "req.md").write_text("# 需求\n正文。\n", encoding="utf-8")
    config_path = project / "qa-agent.yaml"
    config_path.write_text(yaml.safe_dump({"requirements": ".", "output_dir": str(tmp_path / "out")}), encoding="utf-8")
    config = load_config(config_path)

    session = start_session(config, [TaskPlan(mode=Mode.REVIEW)])
    assert all(Path(source.path) != config_path.resolve() for source in session.sources)

    round_dir = config.project_dir / "requirements" / session.requirement_id / "rounds" / "0001"
    round_dir.mkdir(parents=True)
    (round_dir / "result.md").write_text("partial crash output", encoding="utf-8")
    (round_dir / "questions.md").write_text("partial crash questions", encoding="utf-8")

    submit(config, Mode.REVIEW)
    published = publish_round(config)
    assert published.phase == "awaiting_feedback"
    assert "Read the simulated material." in Path(published.result_file).read_text(encoding="utf-8")


def test_curl_full_redaction_and_plain_text_flags_untouched(qa_project):
    curl_file = qa_project.path.parent / "full.curl"
    curl_file.write_text(
        "curl 'https://example.invalid/orders;jsessionid=path-jsess?sign=q-sign' "
        "-H 'Authorization: Token tok-secret' "
        "-H 'Cookie: a=1; JSESSIONID=cookie-jsess' "
        "-H 'X-Sign: hdr-sign' "
        "-H 'Content-Type: application/json' "
        "--data 'orderId=1001&sign=body-sign&ticket=body-ticket'\n",
        encoding="utf-8",
    )
    source = read_source(curl_file, "interfaces")
    for secret in ("path-jsess", "q-sign", "tok-secret", "cookie-jsess", "hdr-sign", "body-sign", "body-ticket"):
        assert secret not in source.text
    assert "Content-Type: application/json" in source.text
    assert "orderId=1001" in source.text

    prose = qa_project.path.parent / "prose.md"
    prose.write_text("选项说明：参数 -b 表示开启批量，参数 -u 表示不限次数。\n", encoding="utf-8")
    prose_source = read_source(prose, "requirements")
    assert "参数 -b 表示开启批量" in prose_source.text and "参数 -u 表示不限次数" in prose_source.text


def test_yaml_dates_html5_omitted_head_literal_image_tag_and_docx_formatting(qa_project):
    yaml_file = qa_project.path.parent / "dated.yaml"
    yaml_file.write_text("created: 2026-11-01\nitem: A\n", encoding="utf-8")
    yaml_source = read_source(yaml_file, "samples")
    assert yaml_source.status == "text" and "2026-11-01" in yaml_source.text

    html_file = qa_project.path.parent / "html5.html"
    html_file.write_text(
        "<html><head><title>T</title><body><main>规则A：参考 [图片 7：示例] 说明<article>补充评论</article></main></body></html>",
        encoding="utf-8",
    )
    html_source = read_source(html_file, "requirements")
    assert html_source.status == "text"
    assert "规则A" in html_source.text and "[图片 7：示例]" in html_source.text and "补充评论" in html_source.text

    docx_file = qa_project.path.parent / "tabs.docx"
    with ZipFile(docx_file, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
            '<w:p><w:r><w:t>列A</w:t><w:tab/><w:t>列B</w:t><w:br/><w:t>第二行</w:t></w:r>'
            '<w:r><w:txbxContent><w:p><w:r><w:t>文本框内容</w:t></w:r></w:p></w:txbxContent></w:r></w:p>'
            '</w:body></w:document>',
        )
    docx_source = read_source(docx_file, "requirements")
    assert "列A\t列B\n第二行" in docx_source.text
    assert docx_source.text.count("文本框内容") == 0

    from pypdf import PdfWriter
    owner_pdf = qa_project.path.parent / "owner-locked.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt(user_password="", owner_password="owner-only-password")
    writer.write(owner_pdf)
    pdf_source = read_source(owner_pdf, "requirements")
    assert pdf_source.status == "native" and not any("已加密" in note for note in pdf_source.notes)
