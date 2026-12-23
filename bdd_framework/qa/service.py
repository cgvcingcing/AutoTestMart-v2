"""Persist one requirement and publish reviewable rounds without running APIs."""

from __future__ import annotations

import errno
import json
import os
import re
import shutil
from datetime import UTC, datetime
from difflib import unified_diff
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile, mkdtemp
from time import perf_counter
from uuid import uuid4

from pydantic import ValidationError

from bdd_framework.infrastructure.files import atomic_write_text
from bdd_framework.infrastructure.workspace_lock import directory_lock
from bdd_framework.qa.checks import check_gherkin
from bdd_framework.qa.config import QAConfig, QAError, require_external
from bdd_framework.qa.inputs import collect_inputs, safe
from bdd_framework.qa.models import (
    GROUP_LABELS,
    MODE_LABELS,
    Draft,
    Feedback,
    Mode,
    Question,
    Session,
    Source,
    Task,
    TaskPlan,
    now,
)

REQUIRED_GROUPS = {Mode.REVIEW: "requirements", Mode.DESIGN: "requirements", Mode.DATA: "samples", Mode.API: "interfaces"}
MATERIALS = {
    "requirements": ["同一个需求的方案正文或原型截图，覆盖本次操作流程、字段规则、成功与异常表现。"],
    "interfaces": ["本次功能涉及的 Charles 抓包导出（File → Export Session，选 HAR 或 JSON Session）、接口说明或保存为文本的 curl；工具会脱敏鉴权头和 Cookie。"],
    "samples": ["本次功能使用的脱敏样本，保留字段名、值类型、编号间的关联；注明哪些是测试环境可用的实体编号。"],
}


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def _child(root: Path, *parts: str) -> Path:
    result = root.joinpath(*parts)
    if not result.resolve().is_relative_to(root.resolve()):
        raise QAError("项目记录路径指向允许目录之外，请检查目录链接。")
    require_external(result)
    return result


def _requirement_dir(config: QAConfig, requirement_id: str) -> Path:
    if not re.fullmatch(r"req-[0-9a-f]{16}", requirement_id):
        raise QAError("需求记录标识无效，请检查项目记录。")
    return _child(config.project_dir, "requirements", requirement_id)


def _state_file(config: QAConfig, requirement_id: str) -> Path:
    return _child(_requirement_dir(config, requirement_id), "state.json")


def _read_json(path: Path) -> object:
    try:
        if path.stat().st_size > 20_000_000:
            raise QAError("项目记录过大，请检查记录文件。")
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise QAError("项目记录无法读取；原文件已保留，请检查后再继续。") from None


def _same_config_identity(session: Session, config: QAConfig) -> bool:
    if session.config_path == str(config.path):
        return True
    recorded = Path(session.config_path)
    return recorded.name == config.path.name


def _path_token(raw: str | Path | None, root: Path) -> str | None:
    if raw is None:
        return None
    target = Path(raw)
    try:
        relative = target.relative_to(root)
        return "rel:" + relative.as_posix()
    except ValueError:
        return "abs:" + str(target)


def _paths_compatible(config: QAConfig, session: Session) -> bool:
    """Allow supplementing previously empty input groups and moving the project directory."""
    old_root = Path(session.config_path).parent
    new_root = config.path.parent
    for group in ("requirements", "interfaces", "samples"):
        old_token = _path_token(session.input_paths.get(group), old_root)
        new_token = _path_token(config.inputs.get(group), new_root)
        if old_token is not None and new_token != old_token:
            return False
    return True


def _load_pointer_session(config: QAConfig) -> Session:
    pointer = _child(config.project_dir, "current-requirement.json")
    if not pointer.exists():
        raise QAError("这个项目还没有任务，请先开始一轮资料整理。")
    identity = _read_json(pointer)
    if not isinstance(identity, dict) or not isinstance(identity.get("requirement_id"), str):
        raise QAError("当前需求记录无效，请检查项目记录。")
    try:
        session = Session.model_validate(_read_json(_state_file(config, identity["requirement_id"])))
    except ValidationError:
        raise QAError("当前任务记录不符合要求；原文件已保留，请检查后再继续。") from None
    if session.requirement_id != identity["requirement_id"]:
        raise QAError("这个目录已有其他配置的任务，不能混用同一份项目记录。")
    return session


def current_session(config: QAConfig) -> Session:
    """Read persisted state without creating directories or collecting materials."""
    session = _load_pointer_session(config)
    if not _same_config_identity(session, config):
        raise QAError("这个目录已有其他配置的任务，不能混用同一份项目记录。")
    return session


def _save(config: QAConfig, session: Session) -> None:
    session.updated_at = now()
    atomic_write_text(_state_file(config, session.requirement_id), _json(session.model_dump(mode="json")))


def _expand_dependents(items: list[Task] | list[TaskPlan], seeds: set[Mode]) -> set[Mode]:
    affected = set(seeds)
    while True:
        expanded = affected | {item.mode for item in items if set(item.depends_on) & affected}
        if expanded == affected:
            return affected
        affected = expanded


def _order(plans: list[TaskPlan]) -> list[TaskPlan]:
    by_mode = {plan.mode: plan for plan in plans}
    if not plans or len(by_mode) != len(plans):
        raise QAError("任务列表为空或包含重复任务，请检查本轮任务。")
    if any(dependency not in by_mode for plan in plans for dependency in plan.depends_on):
        raise QAError("任务依赖不在本轮任务列表中，请补齐依赖或移除这项关联。")
    ordered: list[TaskPlan] = []
    remaining = list(plans)
    while remaining:
        done = {plan.mode for plan in ordered}
        ready = next((plan for plan in remaining if set(plan.depends_on) <= done), None)
        if ready is None:
            raise QAError("任务之间存在循环依赖，请检查关联关系。")
        ordered.append(ready)
        remaining.remove(ready)
    return ordered


def _available(sources: list[Source], group: str) -> bool:
    return any(source.group == group and source.status != "unreadable" for source in sources)


def _runs_dir(config: QAConfig, requirement_id: str) -> Path:
    return _child(_requirement_dir(config, requirement_id), "runs")


def _has_run_evidence(config: QAConfig, requirement_id: str) -> bool:
    directory = _runs_dir(config, requirement_id)
    return directory.is_dir() and any(directory.glob("*.json"))


def record_run_evidence(config: QAConfig, filename: str, payload_json: str) -> Path:
    """Persist redacted run/report evidence under `.qa-agent/requirements/<id>/runs/` and unlock analysis."""
    with directory_lock(config.project_dir, "qa-run-evidence"):
        session = current_session(config)
        directory = _runs_dir(config, session.requirement_id)
        directory.mkdir(parents=True, exist_ok=True)
        safe_name = Path(filename).name
        if not safe_name.endswith(".json"):
            safe_name += ".json"
        target = _child(directory, safe_name)
        atomic_write_text(target, str(safe(payload_json)))
        for task in session.tasks:
            if task.mode == Mode.ANALYSIS and task.status == "skipped":
                task.status = "pending"
                task.summary = "已接入脱敏运行证据，可整理失败分析。"
                task.questions = []
        _save(config, session)
        return target


def _prepare_tasks(
    plans: list[TaskPlan],
    sources: list[Source],
    round_number: int,
    *,
    has_run_evidence: bool = False,
) -> list[Task]:
    tasks: list[Task] = []
    for plan in _order(plans):
        task = Task(mode=plan.mode, depends_on=plan.depends_on, origin_round=round_number)
        group = REQUIRED_GROUPS.get(task.mode)
        if group and not _available(sources, group):
            task.status = "skipped"
            task.summary = f"缺少可读取的{GROUP_LABELS[group]}，本轮暂未整理。"
            task.questions = [Question(category="inputs", question=f"请补充{GROUP_LABELS[group]}。", affected_modes=[task.mode], materials=MATERIALS[group])]
        elif task.mode == Mode.ANALYSIS and not has_run_evidence:
            task.status = "skipped"
            task.summary = "本轮没有已接入的接口运行证据，暂未分析执行失败。"
            task.questions = [Question(category="execution", question="需要分析哪一次接口失败？", affected_modes=[task.mode], materials=[
                "本次失败的脱敏请求与响应、发生时间、测试环境名称，以及预期结果的需求依据；先不用提供真实 token。"
            ])]
        elif task.mode == Mode.REPORT:
            task.status = "drafted"
            task.summary = "本轮资料、任务状态和待确认问题已汇总。"
        blocked = [dependency for dependency in task.depends_on if next(item for item in tasks if item.mode == dependency).status in {"skipped", "failed"}]
        if blocked and task.status == "pending":
            task.status = "skipped"
            task.summary = "依赖的任务尚未完成：" + "、".join(MODE_LABELS[mode] for mode in blocked) + "。"
        tasks.append(task)
    return tasks


def start_session(config: QAConfig, plans: list[TaskPlan], *, title: str | None = None) -> Session:
    ordered = _order(plans)
    with directory_lock(config.project_dir, "qa-start"):
        pointer = _child(config.project_dir, "current-requirement.json")
        if pointer.exists():
            previous = _load_pointer_session(config)
            if previous.phase != "stopped":
                if not _same_config_identity(previous, config):
                    raise QAError("这个目录已有其他配置的任务，不能混用同一份项目记录。")
                if not _paths_compatible(config, previous):
                    raise QAError("已有一个当前需求。切换资料前请明确结束当前需求，已有版本会保留。")
                previous_spec = {task.mode: set(task.depends_on) for task in previous.tasks}
                new_spec = {plan.mode: set(plan.depends_on) for plan in ordered}
                if previous_spec != new_spec:
                    _working(previous)
                    _unchanged(config, previous)
                    existing = {task.mode: task for task in previous.tasks}
                    prepared = _prepare_tasks(
                        ordered,
                        previous.sources,
                        previous.round_number,
                        has_run_evidence=_has_run_evidence(config, previous.requirement_id),
                    )
                    changed_modes = _expand_dependents(
                        ordered,
                        {plan.mode for plan in ordered if plan.mode not in existing or set(plan.depends_on) != set(existing[plan.mode].depends_on)},
                    )
                    previous.tasks = [task if task.mode in changed_modes else existing[task.mode] for task in prepared]
                    previous.changes.append("本轮任务已按当前目标调整：" + "、".join(MODE_LABELS[task.mode] for task in previous.tasks) + "。")
                    _save(config, previous)
                return previous
        started = perf_counter()
        sources, issues, fingerprint = collect_inputs(config)
        primary = next(path for path in config.inputs.values() if path is not None)
        display_title = str(safe(title or (primary.stem if primary.is_file() else primary.name)))
        if not display_title.strip() or len(display_title) > 200:
            raise QAError("需求标题为空或过长，请用一句话说明本次需求。")
        session = Session(
            requirement_id="req-" + uuid4().hex[:16], config_path=str(config.path),
            title=display_title,
            requirement_key=config.requirement_key,
            input_paths={key: str(value) if value else None for key, value in config.inputs.items()},
            source_fingerprint=fingerprint, sources=sources, input_issues=issues,
            tasks=_prepare_tasks(ordered, sources, 1),
            timings_ms={"input_reading": round((perf_counter() - started) * 1000, 3)},
        )
        _save(config, session)
        atomic_write_text(pointer, _json({"requirement_id": session.requirement_id}))
        return session


def _working(session: Session) -> None:
    if session.phase != "working":
        raise QAError("这一版已发布或已停止。请先读取用户反馈，再整理下一版。")


def _check_paths(config: QAConfig, session: Session) -> None:
    if not _paths_compatible(config, session):
        raise QAError("需求资料根路径已改变，请先结束当前需求，避免把不同需求合并。")


def _unchanged(config: QAConfig, session: Session) -> None:
    _check_paths(config, session)
    if collect_inputs(config)[2] != session.source_fingerprint:
        raise QAError("资料已经变化，请先刷新资料并修订受影响的草稿，再发布结果。")


def record_draft(config: QAConfig, mode: Mode, draft: Draft) -> Session:
    with directory_lock(config.project_dir, "qa-record"):
        session = current_session(config)
        _working(session)
        _unchanged(config, session)
        if (draft.requirement_id, draft.round_number, draft.source_fingerprint) != (session.requirement_id, session.round_number, session.source_fingerprint):
            raise QAError("草稿属于其他需求、旧版本或旧资料，不能写入当前任务。")
        task = next((item for item in session.tasks if item.mode == mode), None)
        if task is None:
            raise QAError("这项任务不在本轮范围内。")
        if draft.status == "drafted":
            if task.depends_on and any(item.status != "drafted" for item in session.tasks if item.mode in task.depends_on):
                raise QAError("这项任务依赖的草稿尚未完成，独立任务仍可继续。")
            if mode not in {Mode.REPORT, Mode.ANALYSIS} and not draft.sources:
                raise QAError("草稿需要列出实际阅读的资料及其版本，不能把推断当成无来源的事实。")
            for reference in draft.sources:
                source = next((item for item in session.sources if item.path == reference.path and item.digest == reference.digest), None)
                if source is None or source.status == "unreadable":
                    raise QAError("草稿引用了未读取或版本不一致的资料。")
                if source.visuals and not reference.visuals_reviewed:
                    count = len(source.images) or len(source.visuals)
                    raise QAError(f"{Path(source.path).name} 含 {count} 张图片或扫描页，还未声明逐张阅读（visuals_reviewed）；不能只凭文字提交分析。")
            group = REQUIRED_GROUPS.get(mode)
            if group:
                referenced_paths = {reference.path for reference in draft.sources}
                if not any(source.group == group and source.path in referenced_paths for source in session.sources):
                    raise QAError(f"这项草稿需要引用本轮的{GROUP_LABELS[group]}。")
                reviewed_paths = {reference.path for reference in draft.sources if reference.visuals_reviewed}
                for source in session.sources:
                    if source.group == group and source.status != "unreadable" and source.visuals and source.path not in reviewed_paths:
                        count = len(source.images) or len(source.visuals)
                        raise QAError(f"{Path(source.path).name} 含 {count} 张图片或扫描页，还未声明逐张阅读（visuals_reviewed）；不能只凭文字提交分析。")
            if mode == Mode.ANALYSIS and not _has_run_evidence(config, session.requirement_id):
                raise QAError("当前需求尚未接入正式运行证据，不能记录已完成的失败分析。")
        sanitized = Draft.model_validate(safe(draft.model_dump(mode="json")))
        checks = check_gherkin(sanitized.details) if mode == Mode.DESIGN and sanitized.status == "drafted" else []
        changed = (task.status, task.summary, task.details, task.questions, task.sources) != (sanitized.status, sanitized.summary, sanitized.details, sanitized.questions, sanitized.sources)
        task.checks = checks
        task.status, task.summary, task.details = sanitized.status, sanitized.summary, sanitized.details
        task.questions, task.sources, task.origin_round = sanitized.questions, sanitized.sources, session.round_number
        if changed:
            affected = _expand_dependents(session.tasks, {mode})
            has_evidence = _has_run_evidence(config, session.requirement_id)
            prepared = {
                item.mode: item
                for item in _prepare_tasks(
                    [TaskPlan(mode=item.mode, depends_on=item.depends_on) for item in session.tasks],
                    session.sources,
                    session.round_number,
                    has_run_evidence=has_evidence,
                )
            }
            for item in session.tasks:
                if item.mode != mode and item.mode in affected:
                    required_group = REQUIRED_GROUPS.get(item.mode)
                    if (required_group and not _available(session.sources, required_group)) or (
                        item.mode == Mode.ANALYSIS and not has_evidence
                    ):
                        fresh = prepared[item.mode]
                        item.status, item.summary = fresh.status, fresh.summary
                        item.details, item.questions, item.sources, item.checks = "", fresh.questions, [], []
                    else:
                        item.status = "pending" if task.status == "drafted" else "skipped"
                        item.summary = "依赖的草稿发生变化，需要重新整理。"
                        item.details, item.questions, item.sources, item.checks = "", [], [], []
        _save(config, session)
        return session


def _refresh(config: QAConfig, session: Session, affected: set[Mode]) -> Session:
    _check_paths(config, session)
    started = perf_counter()
    sources, issues, fingerprint = collect_inputs(config)
    old_root = Path(session.config_path).parent
    new_root = config.path.parent
    old_files = {
        (source.group, _path_token(source.path, old_root)): (source.digest, source.status, source.notes)
        for source in session.sources
    }
    new_files = {
        (source.group, _path_token(source.path, new_root)): (source.digest, source.status, source.notes)
        for source in sources
    }
    changed_groups: set[str] = {
        key[0] for key in old_files.keys() | new_files.keys() if old_files.get(key) != new_files.get(key)
    }
    changed_groups |= {
        group for group, path in config.inputs.items()
        if _path_token(session.input_paths.get(group), old_root) != _path_token(path, new_root)
    }
    affected |= {task.mode for task in session.tasks if REQUIRED_GROUPS.get(task.mode) in changed_groups}
    affected |= {task.mode for task in session.tasks if any(
        old_files.get((source.group, _path_token(reference.path, old_root))) != new_files.get((source.group, _path_token(reference.path, old_root)))
        for reference in task.sources for source in session.sources if source.path == reference.path
    )}
    affected = _expand_dependents(session.tasks, affected)
    plans = [TaskPlan(mode=task.mode, depends_on=task.depends_on) for task in session.tasks]
    prepared = _prepare_tasks(
        plans,
        sources,
        session.round_number,
        has_run_evidence=_has_run_evidence(config, session.requirement_id),
    )
    previous = {task.mode: task for task in session.tasks}
    reset_report = Mode.REPORT in affected or bool(changed_groups)
    session.tasks = [
        task if (task.mode in affected or (task.mode == Mode.REPORT and reset_report)) else previous[task.mode]
        for task in prepared
    ]
    if old_root != new_root:
        new_path_by_token = {_path_token(source.path, new_root): source.path for source in sources}
        for task in session.tasks:
            for reference in task.sources:
                token = _path_token(reference.path, old_root)
                if token in new_path_by_token:
                    reference.path = new_path_by_token[token]
    session.config_path = str(config.path)
    session.requirement_key = config.requirement_key
    session.sources, session.input_issues, session.source_fingerprint = sources, issues, fingerprint
    session.input_paths = {key: str(value) if value else None for key, value in config.inputs.items()}
    if changed_groups:
        session.changes.append("资料发生变化，已重新读取：" + "、".join(GROUP_LABELS[group] for group in sorted(changed_groups)) + "。")
    if affected:
        session.changes.append("需要重新整理：" + "、".join(MODE_LABELS[task.mode] for task in session.tasks if task.mode in affected) + "。")
    session.timings_ms["input_reading"] = round((perf_counter() - started) * 1000, 3)
    return session


def refresh_session(config: QAConfig) -> Session:
    with directory_lock(config.project_dir, "qa-refresh"):
        session = current_session(config)
        _working(session)
        _refresh(config, session, set())
        _save(config, session)
        return session


def _documents(session: Session) -> tuple[str, str]:
    heading = f"{session.title} · 第 {session.round_number} 版"
    result = [f"# 任务结果 · {heading}", "", "本轮整理了资料与草稿。新版入口未调用真实接口，也未批量生成业务数据。", ""]
    if session.changes:
        result += ["## 与上一版的变化", ""] + [f"- {change}" for change in session.changes] + [""]
    for task in session.tasks:
        label = {"drafted": "已整理，待评审", "skipped": "本轮跳过", "failed": "整理失败"}[task.status]
        result += [f"## {MODE_LABELS[task.mode]} · {label}", "", task.summary, ""]
        if task.origin_round != session.round_number:
            result += [f"沿用第 {task.origin_round} 版，引用的资料没有变化。", ""]
        if task.checks:
            result += ["工具检查：", ""] + [f"- {check}" for check in task.checks] + [""]
        if task.details:
            result += [task.details, ""]
        if task.sources:
            result += ["阅读依据：", ""] + [f"- {Path(reference.path).name}" for reference in task.sources] + [""]
    result += ["## 资料读取情况", ""]
    reviewed = {reference.path for task in session.tasks if task.status == "drafted" for reference in task.sources if reference.visuals_reviewed}
    for source in session.sources:
        label = {"text": "已提取文字", "native": "需要交互端阅读图片或文档", "unreadable": "未能读取"}[source.status]
        line = f"- {GROUP_LABELS[source.group]} / {Path(source.path).name}：{label}。"
        if source.visuals:
            count = len(source.images) or len(source.visuals)
            line += f"图片 {count} 张，" + ("草稿已声明逐张阅读。" if source.path in reviewed else "尚未有草稿声明阅读。")
        notes = list(dict.fromkeys(note for note in source.notes if not note.startswith("包含 ")))
        result.append(line + "；".join(notes))
    result += ["", "提取文字、记录草稿和用户批注都不代表业务验收通过，也不授予接口写操作权限。", ""]
    review = [f"# 待确认问题 · {heading}", "", f"<!-- qa-feedback:{session.session_id}:{session.round_number} -->", "", "请直接在问题下批注，或改写任何段落；新增问题也可以。不需要固定语法。", ""]
    questions = session.input_issues + [question for task in session.tasks for question in task.questions]
    unique: dict[tuple[str, str], Question] = {}
    for question in questions:
        key = (question.question, question.reason)
        if key not in unique:
            unique[key] = question.model_copy(deep=True)
        else:
            unique[key].materials = list(dict.fromkeys(unique[key].materials + question.materials))
            unique[key].affected_modes = list(dict.fromkeys(unique[key].affected_modes + question.affected_modes))
    for number, question in enumerate(unique.values(), 1):
        review += [f"## {number}. {question.question}", ""]
        if question.reason:
            review += [question.reason, ""]
        if question.affected_modes:
            review += ["影响范围：" + "、".join(MODE_LABELS[mode] for mode in question.affected_modes) + "。", ""]
        if question.materials:
            review += ["需要的资料及范围：", ""] + [f"- {material}" for material in question.materials] + [""]
        review += ["你的批注：", ""]
    if not unique:
        review += ["本轮没有新增资料缺项。请检查任务结果，写下需要修订或确认的内容。", "", "你的批注：", ""]
    review += ["需要结束时，在对话中明确说停止。文档中的批注不会自动批准真实接口执行。", ""]
    documents = "\n".join(result), "\n".join(review)
    if any(len(document) > 3_000_000 for document in documents):
        raise QAError("本轮结果或问题内容过多，请按本次任务范围压缩草稿后再发布。")
    return str(safe(documents[0])), str(safe(documents[1]))


def _export_new(path: Path, content: str) -> None:
    """Atomically export a new artifact; retry only when existing bytes match."""
    require_external(path)
    if path.is_symlink():
        raise QAError("结果路径是文件链接，请选择普通文件路径。")
    path.parent.mkdir(parents=True, exist_ok=True)
    expected = content.encode("utf-8")
    if path.exists():
        if path.read_bytes() == expected:
            return
        raise QAError("同名结果文件已有其他内容，已保留原文件；请移开同名文件后重试发布。")
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=".qa-", delete=False) as file:
            temporary = Path(file.name)
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != expected:
                raise QAError("发布时发现同名文件，已保留原文件，请检查后重试。") from None
        except OSError as error:
            if error.errno not in {errno.EXDEV, errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP}:
                raise
            if path.exists():
                if path.is_symlink() or path.read_bytes() != expected:
                    raise QAError("发布时发现同名文件，已保留原文件，请检查后重试。") from None
            else:
                os.replace(temporary, path)
                temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def publish_round(config: QAConfig) -> Session:
    with directory_lock(config.project_dir, "qa-publish"):
        session = current_session(config)
        if session.phase == "awaiting_feedback":
            return session
        if session.phase == "stopped":
            raise QAError("当前任务已停止，不能发布新的结果。")
        started = perf_counter()
        round_dir = _child(_requirement_dir(config, session.requirement_id), "rounds", f"{session.round_number:04d}")
        if session.phase == "working":
            _unchanged(config, session)
            for task in session.tasks:
                if task.status == "pending":
                    task.status = "skipped"
                    task.summary = "本轮尚未提交有阅读依据的草稿，暂未整理。"
                blocked = [dependency for dependency in task.depends_on if next(item for item in session.tasks if item.mode == dependency).status != "drafted"]
                if blocked and task.status == "drafted":
                    task.status = "skipped"
                    task.summary = "依赖的任务未完成，本轮暂未整理。"
                    task.details, task.sources = "", []
            basename = f"{session.requirement_id}-第{session.round_number}版.md"
            session.result_file = str(config.output_dir / f"任务结果-{basename}")
            session.review_file = str(config.output_dir / f"待确认问题-{basename}")
            result, review = _documents(session)
            session.review_digest = sha256(review.encode()).hexdigest()
            round_dir.parent.mkdir(parents=True, exist_ok=True)
            if not round_dir.exists():
                staging = Path(mkdtemp(prefix=".round-", dir=round_dir.parent))
                try:
                    atomic_write_text(staging / "result.md", result)
                    atomic_write_text(staging / "questions.md", review)
                    os.rename(staging, round_dir)
                finally:
                    if staging.exists():
                        shutil.rmtree(staging)
            elif (round_dir / "state.json").exists():
                if (round_dir / "result.md").read_text(encoding="utf-8") != result or (round_dir / "questions.md").read_text(encoding="utf-8") != review:
                    raise QAError("这一版已存在不同的发布记录，原记录已保留，请检查后继续。")
            else:
                atomic_write_text(_child(round_dir, "result.md"), result)
                atomic_write_text(_child(round_dir, "questions.md"), review)
            session.phase = "publishing"
            _save(config, session)
        result = _child(round_dir, "result.md").read_text(encoding="utf-8")
        review = _child(round_dir, "questions.md").read_text(encoding="utf-8")
        _export_new(Path(session.result_file), result)
        _export_new(Path(session.review_file), review)
        session.phase = "awaiting_feedback"
        session.timings_ms["publishing"] = round((perf_counter() - started) * 1000, 3)
        atomic_write_text(_child(round_dir, "state.json"), _json(session.model_dump(mode="json")))
        _save(config, session)
        return session


def receive_feedback(config: QAConfig, *, path: Path | None = None, note: str | None = None, affected_modes: list[Mode] | None = None) -> Session:
    with directory_lock(config.project_dir, "qa-feedback"):
        session = current_session(config)
        if session.phase != "awaiting_feedback":
            raise QAError("当前没有等待批注的已发布版本。")
        _check_paths(config, session)
        if note is not None and path is not None:
            raise QAError("请提供批注文件或对话批注中的一种。")
        round_dir = _child(_requirement_dir(config, session.requirement_id), "rounds", f"{session.round_number:04d}")
        original = _child(round_dir, "questions.md").read_text(encoding="utf-8")
        if note is not None:
            if not note.strip():
                raise QAError("批注内容为空，请说明需要确认或修改的内容。")
            if len(note.encode("utf-8")) > 1_000_000:
                raise QAError("对话批注超过 1 MB，请只保留本次需求的反馈。")
            text, feedback_path = note, "conversation"
            difference = "对话批注：\n" + note
        else:
            default_review = Path(session.review_file)
            if path is None and not default_review.exists():
                old_root = Path(session.config_path).parent
                try:
                    default_review = config.path.parent / default_review.relative_to(old_root)
                except ValueError:
                    pass
            feedback_file = (path or default_review).expanduser().resolve()
            require_external(feedback_file)
            try:
                if feedback_file.stat().st_size > 1_000_000:
                    raise QAError("批注文件超过 1 MB，请只保留本次需求的反馈。")
                text = feedback_file.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError):
                raise QAError("批注文件无法读取，请检查路径和 UTF-8 编码。") from None
            marker = f"<!-- qa-feedback:{session.session_id}:{session.round_number} -->"
            if marker not in text:
                raise QAError("批注文件属于其他任务或版本，或版本标记被删除；请使用当前问题文件，或转为对话批注。")
            if sha256(text.encode()).hexdigest() == session.review_digest:
                raise QAError("问题文件还没有新增批注；当前继续等待，不会自动生成下一版。")
            feedback_path = str(feedback_file)
            difference = "".join(unified_diff(original.splitlines(keepends=True), text.splitlines(keepends=True), fromfile="previous", tofile="feedback"))
        selected = set(affected_modes if affected_modes is not None else [task.mode for task in session.tasks])
        if not selected <= {task.mode for task in session.tasks}:
            raise QAError("批注影响的任务不在本轮范围内。")
        feedback = Feedback(round_number=session.round_number, path=feedback_path, digest=sha256(text.encode()).hexdigest(), text=str(safe(text)), diff=str(safe(difference)), affected_modes=list(sorted(selected)))
        session.timings_ms["human_waiting"] = round(max(0, (datetime.now(UTC) - datetime.fromisoformat(session.updated_at)).total_seconds()) * 1000, 3)
        session.feedback.append(feedback)
        session.round_number += 1
        session.phase = "working"
        session.changes = [f"已读取第 {feedback.round_number} 版的整份批注及修改差异。"]
        session.result_file, session.review_file, session.review_digest = "", "", ""
        _refresh(config, session, selected)
        _save(config, session)
        return session


def stop_session(config: QAConfig, reason: str) -> Session:
    with directory_lock(config.project_dir, "qa-stop"):
        session = current_session(config)
        if session.phase != "stopped":
            session.phase = "stopped"
            session.stop_reason = str(safe(reason))
            _save(config, session)
        return session
