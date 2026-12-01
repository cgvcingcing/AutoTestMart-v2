"""Host-neutral preparation commands; no execution or approval commands."""

from __future__ import annotations

from functools import wraps
import json
from pathlib import Path

import click
from pydantic import ValidationError

from bdd_framework.infrastructure.workspace_lock import DirectoryLockError
from bdd_framework.qa.checks import check_gherkin
from bdd_framework.qa.config import QAError, load_config, require_external
from bdd_framework.qa.models import Draft, MODE_LABELS, Mode, Session, TaskPlan
from bdd_framework.qa.service import (
    current_session, publish_round, receive_feedback, record_draft,
    refresh_session, start_session, stop_session,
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
    items = [{"source": source.path, "status": source.status, "images": [image.model_dump(mode="json") for image in source.images],
              "visuals": source.visuals} for source in session.sources if source.visuals]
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


if __name__ == "__main__":
    main()
