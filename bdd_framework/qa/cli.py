"""Host-neutral preparation commands; no execution or approval commands."""

from __future__ import annotations

import json
from datetime import datetime
from functools import wraps
from pathlib import Path
from typing import Any

import click
from pydantic import ValidationError

from bdd_framework.infrastructure.files import atomic_write_text
from bdd_framework.infrastructure.workspace_lock import DirectoryLockError
from bdd_framework.qa.checklist import export_manual_checklist, load_scenarios_from_file, parse_manual_checklist
from bdd_framework.qa.checks import check_gherkin, extract_scenarios
from bdd_framework.qa.config import QAConfig, QAError, load_config, require_external
from bdd_framework.qa.executors import discover_executor, load_executors_registry, load_result_file
from bdd_framework.qa.models import MODE_LABELS, Draft, Mode, Session, TaskPlan
from bdd_framework.qa.plan import (
    PlanSpecItem,
    approve_plan,
    build_execution_plan,
    execute_plan,
    is_write_approved,
    load_plan,
    load_plan_spec,
    save_plan,
)
from bdd_framework.qa.reporting import aggregate_report, write_report_bundle
from bdd_framework.qa.service import (
    current_session,
    publish_round,
    receive_feedback,
    record_draft,
    record_run_evidence,
    refresh_session,
    start_session,
    stop_session,
)


def _with_config(function):
    @click.pass_context
    @wraps(function)
    def wrapped(ctx: click.Context, *args, **kwargs):
        path = ctx.find_root().obj.get("config")
        if path is None:
            raise click.ClickException("请指定仓库外的资料路径配置文件。")
        try:
            return function(*args, config=load_config(path), **kwargs)
        except (QAError, DirectoryLockError) as error:
            raise click.ClickException(str(error)) from None
        except ValidationError as error:
            fields = ", ".join(".".join(str(part) for part in issue["loc"]) for issue in error.errors())
            raise click.ClickException(f"草稿或任务格式不符合要求，请检查这些字段：{fields}。") from None
        except OSError:
            raise click.ClickException("本地文件操作失败，已有记录已保留。请检查路径、权限和可用空间后重试。") from None
    return wrapped


def _payload(path: Path) -> object:
    path = path.expanduser().resolve()
    require_external(path)
    try:
        if path.stat().st_size > 1_000_000:
            raise QAError("内部草稿文件过大，请按本轮任务拆分。")
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeError, json.JSONDecodeError):
        raise QAError("内部草稿不是有效的 UTF-8 JSON 文件。") from None


def _emit(session: Session, json_output: bool) -> None:
    if json_output:
        click.echo(session.model_dump_json(indent=2))
        return
    phases = {"working": "正在整理", "publishing": "发布待完成，可重试", "awaiting_feedback": "已发布，等待批注", "stopped": "已停止"}
    click.echo(f"{session.title} · 第 {session.round_number} 版：{phases[session.phase]}")
    for task in session.tasks:
        click.echo(f"- {MODE_LABELS[task.mode]}：{task.summary or '等待整理草稿。'}")
    if session.result_file:
        click.echo(f"任务结果：{session.result_file}")
        click.echo(f"待确认问题：{session.review_file}")


@click.group()
@click.option("--config", type=click.Path(path_type=Path), help="Path-only configuration outside the framework repository.")
@click.pass_context
def main(ctx: click.Context, config: Path | None) -> None:
    """Prepare local QA drafts and iterate from human feedback."""
    ctx.ensure_object(dict)
    ctx.obj["config"] = config


@main.command("start")
@click.option("--mode", multiple=True, type=click.Choice([mode.value for mode in Mode]), help="Tasks selected by the interactive agent.")
@click.option("--plan", type=click.Path(path_type=Path, exists=True, dir_okay=False), help="Agent-managed JSON task list with explicit dependencies.")
@click.option("--title", help="Requirement title taken from the user's task.")
@click.option("--json-output", is_flag=True)
@_with_config
def start_command(mode: tuple[str, ...], plan: Path | None, title: str | None, json_output: bool, config) -> None:
    if plan is not None and mode:
        raise QAError("任务列表和任务选项只需要提供一种。")
    if plan is not None:
        value = _payload(plan)
        if not isinstance(value, list):
            raise QAError("内部任务列表应为 JSON 数组。")
        plans = [TaskPlan.model_validate(item) for item in value]
    else:
        selected = [Mode(value) for value in mode]
        if not selected:
            selected = [Mode.REVIEW if config.inputs["requirements"] else Mode.API if config.inputs["interfaces"] else Mode.DATA, Mode.REPORT]
        plans = [TaskPlan(mode=item) for item in selected]
    _emit(start_session(config, plans, title=title), json_output)


@main.command("status")
@click.option("--json-output", is_flag=True)
@_with_config
def status_command(json_output: bool, config) -> None:
    """Read current state without updating it or starting another round."""
    _emit(current_session(config), json_output)


@main.command("refresh")
@click.option("--json-output", is_flag=True)
@_with_config
def refresh_command(json_output: bool, config) -> None:
    """Re-read materials and invalidate only affected drafts."""
    _emit(refresh_session(config), json_output)


@main.command("record")
@click.argument("draft_file", type=click.Path(path_type=Path, exists=True, dir_okay=False))
@click.option("--mode", required=True, type=click.Choice([mode.value for mode in Mode]))
@click.option("--json-output", is_flag=True)
@_with_config
def record_command(draft_file: Path, mode: str, json_output: bool, config) -> None:
    """Record evidence-linked agent drafts, never execution success."""
    draft = Draft.model_validate(_payload(draft_file))
    _emit(record_draft(config, Mode(mode), draft), json_output)


@main.command("publish")
@click.option("--json-output", is_flag=True)
@_with_config
def publish_command(json_output: bool, config) -> None:
    """Publish a result file and an editable question file for this round."""
    _emit(publish_round(config), json_output)


@main.command("feedback")
@click.argument("feedback_file", required=False, type=click.Path(path_type=Path, exists=True, dir_okay=False))
@click.option("--note", help="Explicit human feedback given in conversation.")
@click.option("--mode", multiple=True, type=click.Choice([mode.value for mode in Mode]), help="Tasks affected by the feedback; defaults to all selected tasks.")
@click.option("--json-output", is_flag=True)
@_with_config
def feedback_command(feedback_file: Path | None, note: str | None, mode: tuple[str, ...], json_output: bool, config) -> None:
    """Read the entire edited question document and its changes."""
    _emit(receive_feedback(config, path=feedback_file, note=note, affected_modes=[Mode(value) for value in mode] if mode else None), json_output)


@main.command("stop")
@click.option("--reason", default="用户明确结束当前任务。", help="Human instruction that ends the current requirement.")
@click.option("--json-output", is_flag=True)
@_with_config
def stop_command(reason: str, json_output: bool, config) -> None:
    _emit(stop_session(config, reason), json_output)


@main.command("visuals")
@click.option("--json-output", is_flag=True)
@_with_config
def visuals_command(json_output: bool, config) -> None:
    """List every image the agent must read before drafting, with tiles for large ones."""
    session = current_session(config)
    items: list[dict[str, Any]] = [
        {
            "source": source.path,
            "status": source.status,
            "images": [image.model_dump(mode="json") for image in source.images],
            "visuals": source.visuals,
        }
        for source in session.sources
        if source.visuals
    ]
    if json_output:
        click.echo(json.dumps(items, ensure_ascii=False, indent=2))
        return
    if not items:
        click.echo("本轮资料没有需要看图的内容。")
    for item in items:
        click.echo(f"{Path(item['source']).name}：{len(item['images']) or len(item['visuals'])} 张")
        for image in item["images"]:
            size = f"{image['width']}×{image['height']}" if image["width"] else "尺寸未知"
            click.echo(f"  [图片 {image['index']:02d}] {image['alt'] or '无替代文字'} · {size}")
            click.echo(f"    文件：{image['path']}")
            if image["tiles"]:
                click.echo(f"    缩略图：{image['overview']}")
                click.echo(f"    切块 {len(image['tiles'])} 张：")
                for tile in image["tiles"]:
                    click.echo(f"      {tile}")
        if not item["images"]:
            for visual in item["visuals"]:
                click.echo(f"  {visual}（需要直接打开阅读图片或扫描页）")


@main.command("check-gherkin")
@click.argument("file", type=click.Path(path_type=Path, exists=True, dir_okay=False))
def check_gherkin_command(file: Path) -> None:
    """Check ```gherkin blocks in a Markdown or draft JSON file before recording."""
    try:
        path = file.expanduser().resolve()
        require_external(path)
        if path.stat().st_size > 1_000_000:
            raise QAError("文件过大，请按本轮任务拆分。")
        text = path.read_text(encoding="utf-8-sig")
        if path.suffix.lower() == ".json":
            value = json.loads(text)
            details = value.get("details") if isinstance(value, dict) else None
            if not isinstance(details, str):
                raise QAError("草稿 JSON 缺少有效的文本 details 字段。")
            text = details
        for line in check_gherkin(text):
            click.echo(line)
    except (QAError, UnicodeError, json.JSONDecodeError, OSError) as error:
        message = (
            str(error)
            if isinstance(error, QAError)
            else "无法读取文件，请检查路径和权限。"
            if isinstance(error, OSError)
            else "文件不是有效的 UTF-8 文本或 JSON。"
        )
        raise click.ClickException(message) from None


@main.command("draft-schema")
def draft_schema_command() -> None:
    """Print the internal draft schema without requiring a project config."""
    click.echo(json.dumps(Draft.model_json_schema(), ensure_ascii=False, indent=2))


def _optional_config(ctx: click.Context) -> QAConfig | None:
    path = ctx.find_root().obj.get("config")
    return load_config(path) if path is not None else None


def _handle_errors(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (QAError, DirectoryLockError) as error:
            raise click.ClickException(str(error)) from None
        except ValidationError as error:
            fields = ", ".join(".".join(str(part) for part in issue["loc"]) for issue in error.errors()[:8])
            raise click.ClickException(f"数据结构不符合协议要求，请检查字段：{fields}。") from None
        except OSError:
            raise click.ClickException("本地文件操作失败，请检查路径、权限和可用空间后重试。") from None
    return wrapped


def _resolve_output_dir(explicit: Path | None, config: QAConfig | None) -> Path:
    target = (explicit or (config.output_dir if config else Path.home() / "Downloads")).expanduser().resolve()
    require_external(target)
    return target


def _session_scenarios(config: QAConfig | None) -> tuple[Session | None, list[dict[str, Any]]]:
    if config is None:
        return None, []
    try:
        session = current_session(config)
    except QAError:
        return None, []
    design = next((task for task in session.tasks if task.mode == Mode.DESIGN and task.details), None)
    return session, (extract_scenarios(design.details) if design is not None else [])


@main.group("executors")
def executors_group() -> None:
    """Discover and inspect external Channel-1 domain executors."""


@executors_group.command("list")
@click.option("--executors", "executors_path", type=click.Path(path_type=Path), default=None, help="外置执行器注册表 YAML 路径")
@click.option("--json-output", is_flag=True, default=False, help="以 JSON 格式输出发现结果")
@click.pass_context
@_handle_errors
def executors_list_command(ctx: click.Context, executors_path: Path | None, json_output: bool) -> None:
    """Discover all registered external executors via `manifest --json`."""
    config = _optional_config(ctx)
    registry = load_executors_registry(executors_path, config_executors=config.executors if config else None)
    discovered: list[dict[str, Any]] = []
    for alias, entry in sorted(registry.items()):
        manifest = discover_executor(entry)
        discovered.append({
            "alias": alias,
            "command": list(entry.command),
            "cwd": str(entry.cwd) if entry.cwd else None,
            "manifest": manifest.model_dump(mode="json"),
        })
    if json_output:
        click.echo(json.dumps(discovered, ensure_ascii=False, indent=2))
        return
    if not discovered:
        click.echo("当前执行器注册表为空。")
        return
    for item in discovered:
        m = item["manifest"]
        click.echo(f"{item['alias']} ({m['executor_id']} v{m['version']}) · {m['name']}")
        for cap in m["capabilities"]:
            mode_tag = "写操作" if cap["mode"] == "write" else "只读/离线"
            gran_tag = "套件1:N" if cap["granularity"] == "suite" else "单场景1:1"
            dry_tag = f" | 预检:{cap['dry_run_flag']}" if cap["supports_dry_run"] and cap["dry_run_flag"] else ""
            click.echo(f"  - {cap['id']} [{mode_tag} · {gran_tag}{dry_tag}]：{cap['summary']}")


@main.group("checklist")
def checklist_group() -> None:
    """Export and parse Channel-3 manual execution checklists."""


@checklist_group.command("export")
@click.option("--gherkin", "gherkin_file", type=click.Path(path_type=Path, exists=True, dir_okay=False), default=None, help="独立的 Gherkin / Markdown / 草稿 JSON 文件（不传时读取当前会话 design 草稿）")
@click.option("--scope", "scopes", multiple=True, help="仅导出指定范围标签（如 @e2e-pending），可重复传参")
@click.option("--title", default=None, help="清单标题")
@click.option("--output", "output_path", type=click.Path(path_type=Path), default=None, help="清单输出路径（必须位于仓库外）")
@click.pass_context
@_handle_errors
def checklist_export_command(
    ctx: click.Context,
    gherkin_file: Path | None,
    scopes: tuple[str, ...],
    title: str | None,
    output_path: Path | None,
) -> None:
    """Export a concise anti-drift manual execution checklist."""
    config = _optional_config(ctx)
    session, scenarios = (None, load_scenarios_from_file(gherkin_file)) if gherkin_file else _session_scenarios(config)
    if not scenarios:
        raise QAError("未找到可导出的 Gherkin 场景；请传 --gherkin <文件>，或先在当前会话中记录 design 草稿。")
    resolved_title = title or (session.title if session else (gherkin_file.stem if gherkin_file else "人工执行核对"))
    req_id = session.requirement_id if session else None
    content = export_manual_checklist(
        scenarios,
        title=resolved_title,
        requirement_id=req_id,
        only_scopes=set(scopes) if scopes else None,
    )
    if output_path is not None:
        target = output_path.expanduser().resolve()
    else:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        stem = f"执行清单-{req_id or resolved_title}-{stamp}.md"
        target = _resolve_output_dir(None, config) / stem
    require_external(target)
    atomic_write_text(target, content)
    click.echo(f"人工执行清单已导出：{target}")


@checklist_group.command("parse")
@click.argument("checklist_file", type=click.Path(path_type=Path, exists=True, dir_okay=False))
@click.option("--json-output", is_flag=True, default=False)
@_handle_errors
def checklist_parse_command(checklist_file: Path, json_output: bool) -> None:
    """Parse a filled manual execution checklist into normalized results."""
    items = parse_manual_checklist(checklist_file)
    if json_output:
        click.echo(json.dumps([item.model_dump(mode="json") for item in items], ensure_ascii=False, indent=2))
        return
    click.echo(f"已解析 {len(items)} 条人工核对项：")
    for item in items:
        click.echo(f"- {item.item_id} [{item.status}] {item.title}" + (f"（{item.note}）" if item.note else ""))


@main.group("plan")
def plan_group() -> None:
    """Create, approve, and run one-page execution plans."""


@plan_group.command("create")
@click.option("--spec", "spec_file", type=click.Path(path_type=Path, exists=True, dir_okay=False), default=None, help="执行计划规格 JSON 文件")
@click.option("--call", "calls", multiple=True, help="快捷指定调用（格式 executor:capability，可重复）")
@click.option("--arg", "extra_args", multiple=True, help="仅单条 --call 时附加的参数，可重复")
@click.option("--dry-run", is_flag=True, default=False, help="对 --call 条目启用只读预检")
@click.option("--title", default=None, help="执行计划标题")
@click.option("--executors", "executors_path", type=click.Path(path_type=Path), default=None, help="外置执行器注册表 YAML 路径")
@click.option("--output-dir", type=click.Path(path_type=Path), default=None, help="计划输出目录（默认 Downloads）")
@click.option("--json-output", is_flag=True, default=False)
@click.pass_context
@_handle_errors
def plan_create_command(
    ctx: click.Context,
    spec_file: Path | None,
    calls: tuple[str, ...],
    extra_args: tuple[str, ...],
    dry_run: bool,
    title: str | None,
    executors_path: Path | None,
    output_dir: Path | None,
    json_output: bool,
) -> None:
    """Generate a fingerprint-bound one-page execution plan (JSON + Markdown)."""
    if spec_file is not None and calls:
        raise QAError("--spec 与 --call 只需提供一种。")
    if spec_file is None and not calls:
        raise QAError("请通过 --spec <json> 或 --call <executor:capability> 指定执行项。")
    config = _optional_config(ctx)
    session, scenarios = _session_scenarios(config)
    registry = load_executors_registry(executors_path, config_executors=config.executors if config else None)
    if spec_file is not None:
        doc = load_plan_spec(spec_file)
        resolved_title = title or doc.title
        specs = doc.entries
        manual_scenarios = doc.manual_scenarios
    else:
        if extra_args and len(calls) > 1:
            raise QAError("多条 --call 传参请使用 --spec JSON 规格文件。")
        specs = []
        for raw_call in calls:
            if ":" not in raw_call:
                raise QAError(f"--call 格式应为 executor:capability，当前为：{raw_call}")
            ex_name, cap_name = raw_call.split(":", 1)
            specs.append(
                PlanSpecItem(
                    executor=ex_name.strip(),
                    capability=cap_name.strip(),
                    args=list(extra_args),
                    dry_run=dry_run,
                )
            )
        resolved_title = title or (session.title if session else "快捷执行计划")
        manual_scenarios = [str(s["scenario_id"]) for s in scenarios if s.get("scope") in {"@e2e-pending", "@unresolved"} and s.get("scenario_id")]

    plan = build_execution_plan(
        title=resolved_title,
        specs=specs,
        registry=registry,
        requirement_id=session.requirement_id if session else None,
        source_fingerprint=session.source_fingerprint if session else "",
        manual_scenarios=manual_scenarios,
    )
    out_dir = _resolve_output_dir(output_dir, config)
    json_path, md_path = save_plan(
        plan,
        out_dir / f"执行计划-{plan.plan_id}.json",
        out_dir / f"执行计划-{plan.plan_id}.md",
    )
    if json_output:
        click.echo(json.dumps({"plan": plan.model_dump(mode="json"), "json_file": str(json_path), "md_file": str(md_path)}, ensure_ascii=False, indent=2))
        return
    click.echo(f"一页执行计划已生成：{md_path}")
    click.echo(f"计划文件：{json_path}")
    click.echo(f"计划指纹：{plan.plan_fingerprint[:16]}")
    if plan.requires_write_approval:
        click.echo("状态：包含写操作，需确认后执行 `qa-agent plan approve <plan.json>`；未确认直接运行将仅执行只读项。")
    else:
        click.echo("状态：纯只读 / 离线计划，可直接执行 `qa-agent plan run <plan.json>`。")


@plan_group.command("approve")
@click.argument("plan_file", type=click.Path(path_type=Path, exists=True, dir_okay=False))
@click.option("--note", default="", help="确认说明")
@click.option("--json-output", is_flag=True, default=False)
@_handle_errors
def plan_approve_command(plan_file: Path, note: str, json_output: bool) -> None:
    """Explicitly approve write operations bound to the current plan fingerprint."""
    plan = load_plan(plan_file)
    approved = approve_plan(plan, note=note)
    md_sibling = plan_file.with_suffix(".md")
    json_path, md_path = save_plan(approved, plan_file, md_sibling if md_sibling.exists() else None)
    if json_output:
        click.echo(approved.model_dump_json(indent=2))
        return
    click.echo(f"已确认执行计划：{json_path}（指纹 {approved.plan_fingerprint[:16]}）")
    if md_path:
        click.echo(f"已同步更新一页计划：{md_path}")


@plan_group.command("run")
@click.argument("plan_file", type=click.Path(path_type=Path, exists=True, dir_okay=False))
@click.option("--executors", "executors_path", type=click.Path(path_type=Path), default=None, help="外置执行器注册表 YAML 路径")
@click.option("--checklist", "checklist_file", type=click.Path(path_type=Path, exists=True, dir_okay=False), default=None, help="可选：合并人工回填清单")
@click.option("--gherkin", "gherkin_file", type=click.Path(path_type=Path, exists=True, dir_okay=False), default=None, help="可选：用于计算场景覆盖的设计态 Gherkin 文件")
@click.option("--output-dir", type=click.Path(path_type=Path), default=None, help="报告输出目录（默认 Downloads）")
@click.option("--json-output", is_flag=True, default=False)
@click.pass_context
@_handle_errors
def plan_run_command(
    ctx: click.Context,
    plan_file: Path,
    executors_path: Path | None,
    checklist_file: Path | None,
    gherkin_file: Path | None,
    output_dir: Path | None,
    json_output: bool,
) -> None:
    """Execute a plan under tiered read/write gating and generate unified offline HTML/MD reports."""
    config = _optional_config(ctx)
    plan = load_plan(plan_file)
    registry = load_executors_registry(
        executors_path,
        config_executors=config.executors if config else None,
        allow_missing=not plan.entries,
    )
    results = execute_plan(plan, registry)
    manual_items = parse_manual_checklist(checklist_file) if checklist_file else []
    session, session_scns = _session_scenarios(config)
    scenarios = load_scenarios_from_file(gherkin_file) if gherkin_file else session_scns

    report = aggregate_report(
        results,
        manual_items=manual_items,
        scenarios=scenarios,
        title=plan.title,
        requirement_id=plan.requirement_id or (session.requirement_id if session else None),
        source_fingerprint=plan.source_fingerprint or (session.source_fingerprint if session else ""),
        plan_id=plan.plan_id,
    )
    out_dir = _resolve_output_dir(output_dir, config)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    written = write_report_bundle(report, output_dir=out_dir, stem=f"测试报告-{plan.plan_id}-{stamp}")
    if config is not None and session is not None:
        record_run_evidence(config, f"{report.report_id}.json", report.model_dump_json(indent=2) + "\n")

    if json_output:
        click.echo(json.dumps({"report": report.model_dump(mode="json"), "files": written}, ensure_ascii=False, indent=2))
        return
    c = report.counts
    click.echo(f"执行完成 · {report.title}")
    click.echo(
        f"统计：总计 {c.total} | 已执行 {c.executed}（通过 {c.passed} / 不通过 {c.failed} / 异常 {c.error} / 观察 {c.observed} / 预检 {c.dry_run}）| 未执行 {c.not_executed}"
    )
    if plan.requires_write_approval and not is_write_approved(plan):
        click.echo("提示：本次计划包含未确认的写操作，已自动跳过，只读项与人工清单已照常汇总。")
    click.echo(f"离线 HTML 报告：{written['html']}")
    click.echo(f"精简 MD 报告：{written['md']}")


@main.group("report")
def report_group() -> None:
    """Build unified offline HTML/MD reports directly from executor results and checklists."""


@report_group.command("build")
@click.option("--result", "result_files", multiple=True, type=click.Path(path_type=Path, exists=True, dir_okay=False), help="标准 atm.result.v1 JSON 文件，可重复传入")
@click.option("--checklist", "checklist_file", type=click.Path(path_type=Path, exists=True, dir_okay=False), default=None, help="可选：已填写的人工执行清单 Markdown")
@click.option("--gherkin", "gherkin_file", type=click.Path(path_type=Path, exists=True, dir_okay=False), default=None, help="可选：上游设计态 Gherkin 文件（计算未测覆盖）")
@click.option("--title", default="联合测试结果报告", help="报告标题")
@click.option("--output-dir", type=click.Path(path_type=Path), default=None, help="报告输出目录（默认 Downloads）")
@click.option("--stem", default=None, help="可选：输出文件名前缀")
@click.option("--json-output", is_flag=True, default=False)
@click.pass_context
@_handle_errors
def report_build_command(
    ctx: click.Context,
    result_files: tuple[Path, ...],
    checklist_file: Path | None,
    gherkin_file: Path | None,
    title: str,
    output_dir: Path | None,
    stem: str | None,
    json_output: bool,
) -> None:
    """Merge 1..N atm.result.v1 JSON files and optional manual checklist into offline HTML/MD reports."""
    if not result_files and checklist_file is None:
        raise QAError("至少提供一份 --result JSON 文件或一份 --checklist 人工清单。")
    config = _optional_config(ctx)
    session, session_scns = _session_scenarios(config)
    results = [load_result_file(path) for path in result_files]
    manual_items = parse_manual_checklist(checklist_file) if checklist_file else []
    scenarios = load_scenarios_from_file(gherkin_file) if gherkin_file else session_scns

    report = aggregate_report(
        results,
        manual_items=manual_items,
        scenarios=scenarios,
        title=title,
        requirement_id=session.requirement_id if session else None,
        source_fingerprint=session.source_fingerprint if session else "",
    )
    out_dir = _resolve_output_dir(output_dir, config)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    written = write_report_bundle(report, output_dir=out_dir, stem=stem or f"测试报告-{stamp}")
    if config is not None and session is not None:
        record_run_evidence(config, f"{report.report_id}.json", report.model_dump_json(indent=2) + "\n")

    if json_output:
        click.echo(json.dumps({"report": report.model_dump(mode="json"), "files": written}, ensure_ascii=False, indent=2))
        return
    c = report.counts
    click.echo(f"报告已生成 · {report.title}")
    click.echo(
        f"统计：总计 {c.total} | 已执行 {c.executed}（通过 {c.passed} / 不通过 {c.failed} / 异常 {c.error} / 观察 {c.observed} / 预检 {c.dry_run}）| 未执行 {c.not_executed}"
    )
    click.echo(f"离线 HTML 报告：{written['html']}")
    click.echo(f"精简 MD 报告：{written['md']}")


if __name__ == "__main__":
    main()
