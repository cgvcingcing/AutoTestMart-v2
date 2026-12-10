"""One-page execution plan generation, fingerprint-bound approval, and tiered execution."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from bdd_framework.config.redaction import redact_data
from bdd_framework.infrastructure.files import atomic_write_text
from bdd_framework.qa.config import QAError, require_external
from bdd_framework.qa.contracts import (
    ExecutionPlan,
    ExecutionResult,
    ExecutorManifest,
    PlanApproval,
    PlanEntry,
    ResultItem,
    ResultSummary,
    compute_plan_fingerprint,
)
from bdd_framework.qa.executors import (
    RegisteredExecutor,
    discover_executor,
    run_plan_entry,
)


class PlanSpecItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    executor: str = Field(min_length=1)
    capability: str = Field(min_length=1)
    args: list[str] = Field(default_factory=list)
    scenario_id: str | None = None
    scenario_map: dict[str, str] = Field(default_factory=dict)
    title: str = ""
    dry_run: bool = False


class PlanSpecDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    entries: list[PlanSpecItem] = Field(default_factory=list)
    manual_scenarios: list[str] = Field(default_factory=list)


def load_plan_spec(path: Path) -> PlanSpecDocument:
    resolved = path.expanduser().resolve()
    require_external(resolved)
    try:
        if resolved.stat().st_size > 1_000_000:
            raise QAError("执行计划输入规格过大。")
        raw = json.loads(resolved.read_text(encoding="utf-8-sig"))
        return PlanSpecDocument.model_validate(raw)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise QAError(f"无法读取执行计划规格 JSON：{resolved}") from None
    except ValidationError as exc:
        fields = ", ".join(".".join(str(part) for part in issue["loc"]) for issue in exc.errors()[:8])
        raise QAError(f"执行计划规格字段无效：{fields}。") from None


def build_execution_plan(
    *,
    title: str,
    specs: list[PlanSpecItem],
    registry: dict[str, RegisteredExecutor],
    requirement_id: str | None = None,
    source_fingerprint: str = "",
    manual_scenarios: list[str] | None = None,
    manifests: dict[str, ExecutorManifest] | None = None,
) -> ExecutionPlan:
    """Resolve executor manifests and construct a fingerprint-bound `atm.plan.v1` plan."""
    if not specs and not manual_scenarios:
        raise QAError("执行计划至少需要包含一条执行器调用或一条人工场景。")

    discovered: dict[str, ExecutorManifest] = dict(manifests or {})
    entries: list[PlanEntry] = []
    for index, spec in enumerate(specs, 1):
        if spec.executor not in registry:
            known = "、".join(sorted(registry)) or "无"
            raise QAError(f"执行器「{spec.executor}」未在外部注册表中登记（已登记：{known}）。")
        if spec.executor not in discovered:
            discovered[spec.executor] = discover_executor(registry[spec.executor])
        manifest = discovered[spec.executor]
        cap = manifest.capability(spec.capability)
        if cap is None:
            available = "、".join(item.id for item in manifest.capabilities)
            raise QAError(f"执行器「{spec.executor}」不支持能力「{spec.capability}」（支持：{available}）。")
        if spec.dry_run and not cap.supports_dry_run:
            raise QAError(f"能力「{spec.executor}:{spec.capability}」不支持只读预检模式（dry_run）。")

        effective_mode = "read" if spec.dry_run else cap.mode
        entries.append(
            PlanEntry(
                entry_id=f"step-{index:02d}",
                executor=spec.executor,
                executor_id=manifest.executor_id,
                executor_version=manifest.version,
                capability=cap.id,
                command=list(cap.command),
                args=list(spec.args),
                scenario_id=spec.scenario_id,
                scenario_map=dict(spec.scenario_map),
                title=spec.title or cap.summary,
                mode=cap.mode,
                effective_mode=effective_mode,
                dry_run=spec.dry_run,
                dry_run_flag=cap.dry_run_flag,
                result_flag=list(cap.result_flag),
                supports_scenario_id=cap.supports_scenario_id,
                supports_output_file=cap.supports_output_file,
                side_effects=[] if spec.dry_run else list(cap.side_effects),
                credential_sources=list(cap.credential_sources),
            )
        )

    plan = ExecutionPlan(
        title=str(redact_data(title)),
        requirement_id=requirement_id,
        source_fingerprint=source_fingerprint,
        requires_write_approval=any(entry.effective_mode == "write" for entry in entries),
        entries=entries,
        manual_scenarios=list(dict.fromkeys(manual_scenarios or [])),
    )
    plan.plan_fingerprint = compute_plan_fingerprint(plan)
    return plan


def render_execution_plan_md(plan: ExecutionPlan) -> str:
    """Render a compact one-page Markdown plan for second human confirmation."""
    writes = [entry for entry in plan.entries if entry.effective_mode == "write"]
    reads = [entry for entry in plan.entries if entry.effective_mode == "read"]
    approval_text = (
        "无需写操作审批（纯只读 / 离线计划）"
        if not plan.requires_write_approval
        else (
            f"已确认（{plan.approval.approved_at}）"
            if is_write_approved(plan) and plan.approval is not None
            else "待确认（未确认前写操作将自动跳过，只读与人工项可继续）"
        )
    )
    lines: list[str] = [
        f"# 一页执行计划 · {plan.title}",
        "",
        f"- **计划编号**：`{plan.plan_id}`",
        f"- **计划指纹**：`{plan.plan_fingerprint[:16]}`（任意命令、参数、场景或资料变动后旧确认自动失效）",
        f"- **覆盖概览**：自动只读 **{len(reads)}** 项 / 自动写操作 **{len(writes)}** 项 / 人工清单 **{len(plan.manual_scenarios)}** 项",
        f"- **写操作确认状态**：{approval_text}",
    ]
    if plan.requirement_id:
        lines.append(f"- **关联需求**：`{plan.requirement_id}`")

    cred_sources = sorted({src for entry in plan.entries for src in entry.credential_sources if src})
    if cred_sources:
        lines.append(f"- **凭据来源（仅本地读取，绝不落明文）**：{'、'.join(f'`{s}`' for s in cred_sources)}")
    lines.append("")

    if writes:
        lines.extend([
            "## 写操作清单（需用户明确确认）",
            "",
            "| 步骤 | 执行器 / 能力 | 关联场景 | 命令参数 | 写副作用说明 |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ])
        for entry in writes:
            scn = entry.scenario_id or (f"映射 {len(entry.scenario_map)} 项" if entry.scenario_map else "快捷直跑")
            cmd_str = " ".join([*entry.command, *entry.args])
            effects = "；".join(entry.side_effects) or "修改目标环境状态"
            lines.append(
                f"| `{entry.entry_id}` | `{entry.executor}` / `{entry.capability}` | {scn} | `{cmd_str}` | {effects} |"
            )
        lines.append("")

    if reads:
        lines.extend([
            "## 只读与离线核验清单（免写审批）",
            "",
            "| 步骤 | 执行器 / 能力 | 关联场景 | 模式 | 命令参数 |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ])
        for entry in reads:
            scn = entry.scenario_id or (f"映射 {len(entry.scenario_map)} 项" if entry.scenario_map else "快捷直跑")
            mode_label = "只读预检 (dry-run)" if entry.dry_run else "纯只读 / 离线"
            cmd_str = " ".join([*entry.command, *entry.args])
            lines.append(
                f"| `{entry.entry_id}` | `{entry.executor}` / `{entry.capability}` | {scn} | {mode_label} | `{cmd_str}` |"
            )
        lines.append("")

    if plan.manual_scenarios:
        lines.extend([
            "## 通道 3 · 人工执行场景（无需执行授权）",
            "",
            "- " + "、".join(f"`{scn}`" for scn in plan.manual_scenarios),
            "",
        ])

    lines.extend([
        "## 安全边界说明",
        "",
        "- 批注待确认问题文档不等于批准写操作；写操作授权仅来自对本计划指纹的明确确认。",
        "- 未确认写操作时执行本计划，写步骤会自动标为 `skipped`，只读审计与人工清单照常推进。",
        "",
    ])
    return str(redact_data("\n".join(lines)))


def save_plan(plan: ExecutionPlan, json_path: Path, md_path: Path | None = None) -> tuple[Path, Path | None]:
    resolved_json = json_path.expanduser().resolve()
    require_external(resolved_json)
    atomic_write_text(resolved_json, plan.model_dump_json(indent=2) + "\n")
    written_md: Path | None = None
    if md_path is not None:
        resolved_md = md_path.expanduser().resolve()
        require_external(resolved_md)
        atomic_write_text(resolved_md, render_execution_plan_md(plan))
        written_md = resolved_md
    return resolved_json, written_md


def load_plan(path: Path) -> ExecutionPlan:
    resolved = path.expanduser().resolve()
    require_external(resolved)
    try:
        if resolved.stat().st_size > 2_000_000:
            raise QAError("执行计划文件过大。")
        raw = json.loads(resolved.read_text(encoding="utf-8-sig"))
        return ExecutionPlan.model_validate(raw)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise QAError(f"无法读取执行计划文件：{resolved}") from None
    except ValidationError as exc:
        fields = ", ".join(".".join(str(part) for part in issue["loc"]) for issue in exc.errors()[:8])
        raise QAError(f"执行计划不符合 atm.plan.v1 格式（字段：{fields}）。") from None


def is_write_approved(plan: ExecutionPlan) -> bool:
    if not plan.requires_write_approval:
        return True
    if plan.approval is None or not plan.approval.approved:
        return False
    expected = compute_plan_fingerprint(plan)
    return plan.approval.plan_fingerprint == expected and plan.plan_fingerprint == expected


def approve_plan(plan: ExecutionPlan, *, note: str = "") -> ExecutionPlan:
    expected = compute_plan_fingerprint(plan)
    if plan.plan_fingerprint and plan.plan_fingerprint != expected:
        raise QAError("执行计划内容在生成后被修改，指纹不一致；请重新生成计划后再确认。")
    return plan.model_copy(
        update={
            "plan_fingerprint": expected,
            "approval": PlanApproval(
                approved=True,
                plan_fingerprint=expected,
                note=str(redact_data(note or "用户已明确确认本执行计划的写操作范围。")),
            ),
        }
    )


def execute_plan(
    plan: ExecutionPlan,
    registry: dict[str, RegisteredExecutor],
) -> list[ExecutionResult]:
    """Run all read-only entries and any fingerprint-approved write entries."""
    expected = compute_plan_fingerprint(plan)
    if plan.plan_fingerprint and plan.plan_fingerprint != expected:
        raise QAError("执行计划已被修改且指纹失效，已阻止执行；请重新生成并确认执行计划。")
    write_allowed = is_write_approved(plan)
    results: list[ExecutionResult] = []
    for entry in plan.entries:
        if entry.effective_mode == "write" and not write_allowed:
            skip_note = "未获写操作授权，已按分级门禁跳过；只读审计与人工清单继续。"
            results.append(
                ExecutionResult(
                    executor_id=entry.executor_id,
                    capability=entry.capability,
                    scenario_id=entry.scenario_id,
                    status="skipped",
                    mode="write",
                    dry_run=False,
                    summary=ResultSummary(total=1, skipped=1, headline=skip_note),
                    items=[
                        ResultItem(
                            item_id=entry.entry_id,
                            scenario_id=entry.scenario_id,
                            title=entry.title or f"{entry.executor_id}:{entry.capability}",
                            category=entry.executor_id,
                            status="skipped",
                            channel="executor",
                            note=skip_note,
                        )
                    ],
                    meta={"executor_version": entry.executor_version, "skip_reason": "write_unapproved"},
                )
            )
            continue
        if entry.executor not in registry:
            raise QAError(f"执行计划引用的执行器「{entry.executor}」不在当前注册表中。")
        results.append(run_plan_entry(registry[entry.executor], entry))
    return results
