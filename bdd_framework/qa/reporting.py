"""Unified multi-channel test report aggregation and standalone offline HTML/MD renderers."""

from __future__ import annotations

import html
import json
from collections import Counter
from pathlib import Path
from typing import Any

from bdd_framework.config.redaction import (
    contains_unredacted_sensitive_data,
    redact_data,
)
from bdd_framework.infrastructure.files import atomic_write_text
from bdd_framework.qa.config import require_external
from bdd_framework.qa.contracts import (
    ExecutionResult,
    FindingGroup,
    ItemStatus,
    ReportCounts,
    ReportEntry,
    ResultItem,
    UnifiedReport,
)

_SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}
_STATUS_ORDER = {
    "failed": 0,
    "error": 1,
    "observed": 2,
    "blocked": 3,
    "skipped": 4,
    "untested": 5,
    "dry_run": 6,
    "passed": 7,
}
_STATUS_LABELS: dict[ItemStatus, str] = {
    "passed": "通过",
    "failed": "不通过",
    "error": "执行异常",
    "observed": "观察项",
    "dry_run": "只读预检",
    "blocked": "阻塞",
    "skipped": "已跳过",
    "untested": "未测",
}
_EXECUTED_STATUSES = frozenset({"passed", "failed", "error", "observed", "dry_run"})
_NOT_EXECUTED_STATUSES = frozenset({"blocked", "skipped", "untested"})


def aggregate_report(
    results: list[ExecutionResult],
    *,
    manual_items: list[ResultItem] | None = None,
    scenarios: list[dict[str, Any]] | None = None,
    title: str = "自动化与人工联合测试报告",
    requirement_id: str | None = None,
    source_fingerprint: str = "",
    plan_id: str | None = None,
) -> UnifiedReport:
    """Merge Channel-1 executor envelopes, Channel-3 manual checklists, and upstream scenarios."""
    entries: list[ReportEntry] = []
    channels: Counter[str] = Counter()
    executors_meta: dict[tuple[str, str], dict[str, Any]] = {}
    target_origins: dict[str, str] = {}
    seeds: list[str] = []
    redaction_warnings: list[str] = []
    total_duration_ms = 0.0

    for res in results:
        total_duration_ms += res.duration_ms
        ver = str(res.meta.get("executor_version") or "")
        executors_meta[(res.executor_id, res.capability)] = {
            "executor_id": res.executor_id,
            "capability": res.capability,
            "version": ver,
            "mode": res.mode,
            "status": res.status,
            "duration_ms": round(res.duration_ms, 2),
        }
        for key, origin_val in res.target_origins.items():
            target_origins[f"{res.executor_id}.{key}"] = origin_val
        if res.meta.get("seed") is not None:
            seeds.append(f"{res.executor_id}:{res.capability}={res.meta['seed']}")
        if res.meta.get("redaction_warning"):
            redaction_warnings.append(f"{res.executor_id}:{res.capability}｜{res.meta['redaction_warning']}")

        source_items = res.items
        if not source_items:
            fallback_note = res.error.message if res.error else res.summary.headline
            source_items = [
                ResultItem(
                    item_id=res.run_id,
                    scenario_id=res.scenario_id,
                    title=f"{res.executor_id}:{res.capability}",
                    category=res.executor_id,
                    status=res.status,
                    channel="executor",
                    duration_ms=res.duration_ms,
                    note=fallback_note,
                )
            ]

        for idx, item in enumerate(source_items):
            ch_label = f"{res.executor_id}"
            channels[ch_label] += 1
            entries.append(
                ReportEntry(
                    entry_id=item.item_id,
                    scenario_id=item.scenario_id or (res.scenario_id if len(source_items) == 1 else None),
                    title=item.title,
                    category=item.category or res.capability,
                    channel=item.channel,
                    executor_id=res.executor_id,
                    capability=res.capability,
                    mode=res.mode,
                    status=item.status,
                    duration_ms=item.duration_ms or (res.duration_ms if len(source_items) == 1 else 0.0),
                    identifiers=dict(item.identifiers),
                    metrics=dict(item.metrics),
                    findings=list(item.findings),
                    steps=list(res.steps) if idx == 0 and len(source_items) == 1 else [],
                    error=res.error if item.status == "error" else None,
                    details=dict(item.details),
                    artifacts=dict(res.artifacts),
                    note=item.note,
                )
            )

    for item in manual_items or []:
        channels["manual"] += 1
        entries.append(
            ReportEntry(
                entry_id=item.item_id,
                scenario_id=item.scenario_id,
                title=item.title,
                category=item.category or "人工执行清单",
                channel="manual",
                executor_id="manual",
                capability="checklist",
                mode="read",
                status=item.status,
                duration_ms=item.duration_ms,
                identifiers=dict(item.identifiers),
                metrics=dict(item.metrics),
                findings=list(item.findings),
                details=dict(item.details),
                note=item.note,
            )
        )

    covered_scns = {entry.scenario_id for entry in entries if entry.scenario_id}
    for scn in scenarios or []:
        scn_id = str(scn.get("scenario_id") or "").strip()
        if not scn_id or scn_id in covered_scns:
            continue
        channels["unassigned"] += 1
        entries.append(
            ReportEntry(
                entry_id=scn_id,
                scenario_id=scn_id,
                title=str(scn.get("name") or "未命名场景"),
                category=str(scn.get("feature") or scn.get("scope") or "待覆盖场景"),
                channel="manual",
                executor_id="manual",
                capability="unassigned",
                mode="read",
                status="untested",
                note=f"设计态场景（{scn.get('scope', '@unresolved')}）尚未接入执行结果或人工回填。",
            )
        )

    entries.sort(key=lambda e: (_STATUS_ORDER.get(e.status, 9), e.scenario_id or "", e.entry_id))

    counts = ReportCounts(total=len(entries))
    unexecuted_notes: list[dict[str, str]] = []
    for entry in entries:
        setattr(counts, entry.status, getattr(counts, entry.status) + 1)
        if entry.status in _EXECUTED_STATUSES:
            counts.executed += 1
        elif entry.status in _NOT_EXECUTED_STATUSES:
            counts.not_executed += 1
            unexecuted_notes.append({
                "id": entry.scenario_id or entry.entry_id,
                "title": entry.title,
                "status": _STATUS_LABELS[entry.status],
                "channel": entry.executor_id or entry.channel,
                "reason": entry.note or "尚未执行或缺少执行条件。",
            })

    grouped: dict[tuple[str, str], FindingGroup] = {}
    for entry in entries:
        ref_id = entry.scenario_id or entry.entry_id
        for finding in entry.findings:
            group_key = (finding.severity, finding.code)
            if group_key not in grouped:
                grouped[group_key] = FindingGroup(
                    code=finding.code,
                    severity=finding.severity,
                    source=finding.source,
                    count=1,
                    items=[ref_id],
                    sample_message=finding.message,
                    sample_expected=finding.expected,
                    sample_actual=finding.actual,
                    hint=finding.hint,
                )
            else:
                grp = grouped[group_key]
                grp.count += 1
                if ref_id not in grp.items:
                    grp.items.append(ref_id)
                if not grp.hint and finding.hint:
                    grp.hint = finding.hint
        if entry.error is not None:
            group_key = ("error", entry.error.code)
            if group_key not in grouped:
                grouped[group_key] = FindingGroup(
                    code=entry.error.code,
                    severity="error",
                    source=entry.executor_id or "executor",
                    count=1,
                    items=[ref_id],
                    sample_message=entry.error.message,
                    hint=f"执行异常发生在步骤 {entry.error.step}" if entry.error.step else "执行器运行异常（退出码 2）",
                )
            else:
                grp = grouped[group_key]
                grp.count += 1
                if ref_id not in grp.items:
                    grp.items.append(ref_id)

    finding_groups = sorted(
        grouped.values(),
        key=lambda g: (_SEVERITY_ORDER.get(g.severity, 9), -g.count, g.code),
    )

    report = UnifiedReport(
        title=str(redact_data(title)),
        requirement_id=requirement_id,
        source_fingerprint=source_fingerprint,
        plan_id=plan_id,
        total_duration_ms=round(total_duration_ms, 2),
        counts=counts,
        channels=dict(channels),
        executors=list(executors_meta.values()),
        target_origins=target_origins,
        seeds=list(dict.fromkeys(seeds)),
        redaction_clean=not redaction_warnings,
        redaction_warnings=redaction_warnings,
        finding_groups=finding_groups,
        entries=entries,
        unexecuted_notes=unexecuted_notes,
    )
    payload = report.model_dump(mode="json")
    if contains_unredacted_sensitive_data(payload):
        sanitized = redact_data(payload)
        sanitized["redaction_clean"] = False
        warnings = list(sanitized.get("redaction_warnings") or [])
        warnings.append("统一报告落盘前二次扫描检测到潜在敏感值，已自动脱敏。")
        sanitized["redaction_warnings"] = list(dict.fromkeys(warnings))
        report = UnifiedReport.model_validate(sanitized)
    return report


def _fmt_identifiers(identifiers: dict[str, Any]) -> str:
    parts: list[str] = []
    for key, val in identifiers.items():
        if isinstance(val, list):
            if val:
                shown = ", ".join(str(x) for x in val[:3])
                if len(val) > 3:
                    shown += f" (+{len(val) - 3})"
                parts.append(f"{key}:{shown}")
        elif val not in (None, ""):
            parts.append(f"{key}:{val}")
    return " | ".join(parts) or "-"


def render_report_markdown(report: UnifiedReport) -> str:
    """Render concise Markdown summary suitable for pasting into chat or issue trackers."""
    c = report.counts
    pass_rate = f"{(c.passed / c.executed * 100):.1f}%" if c.executed else "0.0%"
    lines: list[str] = [
        f"# 测试结果报告 · {report.title}",
        "",
        f"- **生成时间**：{report.generated_at}",
        f"- **执行统计**：总计 **{c.total}** 项（已执行 **{c.executed}** / 未执行 **{c.not_executed}**；已执行通过率 **{pass_rate}**）",
        f"- **明细分布**：通过 {c.passed} · 不通过 {c.failed} · 执行异常 {c.error} · 观察项 {c.observed} · 预检 {c.dry_run} · 阻塞 {c.blocked} · 跳过 {c.skipped} · 未测 {c.untested}",
        f"- **总耗时**：{report.total_duration_ms / 1000.0:.2f}s | **脱敏校验**：{'通过' if report.redaction_clean else '已自动二次脱敏'}",
    ]
    if report.requirement_id:
        lines.append(f"- **关联需求**：`{report.requirement_id}`")
    lines.append("")

    if report.finding_groups:
        lines.extend([
            "## 缺陷与观察项聚合",
            "",
            "| 级别 | 错误码 | 命中次数 | 涉及项 | 说明 | 期望 / 实际 | 排查提示 |",
            "| :---: | :--- | :---: | :--- | :--- | :--- | :--- |",
        ])
        for grp in report.finding_groups:
            refs = ", ".join(f"`{x}`" for x in grp.items[:5])
            if len(grp.items) > 5:
                refs += f" 等共 {len(grp.items)} 项"
            exp_act = (
                f"期望 `{grp.sample_expected}` / 实际 `{grp.sample_actual}`"
                if (grp.sample_expected or grp.sample_actual)
                else "-"
            )
            lines.append(
                f"| `{grp.severity.upper()}` | `{grp.code}` | {grp.count} | {refs} | "
                f"{grp.sample_message} | {exp_act} | {grp.hint or '-'} |"
            )
        lines.append("")

    notable = [e for e in report.entries if e.status in {"failed", "error", "observed", "blocked"}]
    if notable:
        lines.extend([
            "## 异常与重点关注明细",
            "",
            "| 标识 | 结论 | 通道 | 标题 | 关键单号 | 说明 / 错误码 |",
            "| :--- | :---: | :--- | :--- | :--- | :--- |",
        ])
        for entry in notable:
            ident = entry.scenario_id or entry.entry_id
            codes = ", ".join(sorted({f.code for f in entry.findings})) or (entry.error.code if entry.error else "")
            desc = codes or entry.note or "-"
            lines.append(
                f"| `{ident}` | **{_STATUS_LABELS[entry.status]}** | `{entry.executor_id or entry.channel}` | "
                f"{entry.title} | {_fmt_identifiers(entry.identifiers)} | {desc} |"
            )
        lines.append("")

    if report.unexecuted_notes:
        lines.extend([
            "## 未执行与跳过项（诚实边界）",
            "",
            "| 标识 | 状态 | 通道 | 标题 | 原因 |",
            "| :--- | :---: | :--- | :--- | :--- |",
        ])
        for row in report.unexecuted_notes:
            lines.append(f"| `{row['id']}` | {row['status']} | `{row['channel']}` | {row['title']} | {row['reason']} |")
        lines.append("")

    return "\n".join(lines)


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _safe_json_for_script(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")


def _copy_defects_markdown(report: UnifiedReport, *, only_errors: bool = False) -> str:
    groups = [g for g in report.finding_groups if (g.severity == "error" if only_errors else True)]
    header = f"### {'阻断缺陷 (Error)' if only_errors else '缺陷与观察项汇总'} · {report.title}"
    if not groups:
        return f"{header}\n\n当前无命中项。"
    lines = [header, ""]
    for idx, grp in enumerate(groups, 1):
        refs = ", ".join(grp.items[:6]) + (f" 等共 {len(grp.items)} 项" if len(grp.items) > 6 else "")
        lines.append(f"{idx}. **[{grp.severity.upper()}] `{grp.code}`**（×{grp.count}，涉及：{refs}）：{grp.sample_message}")
        if grp.sample_expected or grp.sample_actual:
            lines.append(f"   - 期望：`{grp.sample_expected or '-'}` ｜ 实际：`{grp.sample_actual or '-'}`")
        if grp.hint:
            lines.append(f"   - 建议：{grp.hint}")
    return "\n".join(lines)


def render_report_html(report: UnifiedReport) -> str:
    """Render a self-contained zero-CDN offline interactive HTML report."""
    c = report.counts
    pass_rate = f"{(c.passed / c.executed * 100):.1f}%" if c.executed else "—"
    channel_options = sorted({e.executor_id or e.channel for e in report.entries})
    category_options = sorted({e.category for e in report.entries if e.category})

    copy_all_md = _copy_defects_markdown(report, only_errors=False)
    copy_err_md = _copy_defects_markdown(report, only_errors=True)

    finding_cards_html: list[str] = []
    for grp in report.finding_groups:
        refs = ", ".join(f"<code>{_esc(x)}</code>" for x in grp.items[:8])
        if len(grp.items) > 8:
            refs += f" 等共 {len(grp.items)} 项"
        exp_html = ""
        if grp.sample_expected or grp.sample_actual:
            exp_html = (
                f"<div class='kv-diff'><span><b>期望</b>：<code>{_esc(grp.sample_expected or '-')}</code></span>"
                f"<span><b>实际</b>：<code>{_esc(grp.sample_actual or '-')}</code></span></div>"
            )
        hint_html = f"<div class='hint'>💡 {_esc(grp.hint)}</div>" if grp.hint else ""
        finding_cards_html.append(
            f"<div class='finding-card sev-{_esc(grp.severity)}' data-code='{_esc(grp.code)}'>"
            f"<div class='finding-head'>"
            f"<span class='badge sev-{_esc(grp.severity)}'>{_esc(grp.severity.upper())}</span>"
            f"<code class='code-tag'>{_esc(grp.code)}</code>"
            f"<span class='count-pill'>×{grp.count}</span>"
            f"<span class='source-tag'>{_esc(grp.source or 'rule')}</span>"
            f"<button type='button' class='mini-btn' data-filter-code='{_esc(grp.code)}'>筛选关联项</button>"
            f"</div>"
            f"<div class='finding-msg'>{_esc(grp.sample_message)}</div>"
            f"{exp_html}{hint_html}"
            f"<div class='finding-refs'>涉及：{refs}</div>"
            f"</div>"
        )

    rows_html: list[str] = []
    for idx, entry in enumerate(report.entries):
        ident = entry.scenario_id or entry.entry_id
        channel_key = entry.executor_id or entry.channel
        id_summary = _fmt_identifiers(entry.identifiers)
        codes = sorted({f.code for f in entry.findings} | ({entry.error.code} if entry.error else set()))
        search_blob = " ".join([
            ident, entry.entry_id, entry.title, entry.category, channel_key,
            id_summary, " ".join(codes), entry.note,
        ]).lower()

        detail_parts: list[str] = []
        if entry.note:
            detail_parts.append(f"<p class='detail-note'><b>说明</b>：{_esc(entry.note)}</p>")
        if entry.error is not None:
            detail_parts.append(
                f"<div class='err-box'><b>执行异常 [{_esc(entry.error.code)}]</b>"
                f"{' (' + _esc(entry.error.step) + ')' if entry.error.step else ''}：{_esc(entry.error.message)}</div>"
            )
        if entry.findings:
            finding_row_items: list[str] = []
            for f in entry.findings:
                hint_bit = f"<br><span class='muted'>💡 {_esc(f.hint)}</span>" if f.hint else ""
                finding_row_items.append(
                    f"<tr><td><span class='badge sev-{_esc(f.severity)}'>{_esc(f.severity.upper())}</span></td>"
                    f"<td><code>{_esc(f.code)}</code></td><td>{_esc(f.target or f.source or '-')}</td>"
                    f"<td><code>{_esc(f.expected or '-')}</code></td><td><code>{_esc(f.actual or '-')}</code></td>"
                    f"<td>{_esc(f.message)}{hint_bit}</td></tr>"
                )
            f_rows = "".join(finding_row_items)
            detail_parts.append(
                "<table class='sub-table'><thead><tr><th>级别</th><th>错误码</th><th>目标</th>"
                f"<th>期望</th><th>实际</th><th>说明</th></tr></thead><tbody>{f_rows}</tbody></table>"
            )
        if entry.metrics:
            m_pills = " ".join(
                f"<span class='meta-pill'><b>{_esc(k)}</b>: {_esc(v)}</span>"
                for k, v in entry.metrics.items()
            )
            detail_parts.append(f"<div class='pill-row'>{m_pills}</div>")
        if entry.steps:
            s_rows = "".join(
                f"<tr><td>{_esc(s.name)}</td><td>{_esc(s.side_effect)}</td><td>{_esc(s.status)}</td>"
                f"<td>{s.duration_ms:.1f}ms</td><td>{_esc(s.detail or '-')}</td></tr>"
                for s in entry.steps
            )
            detail_parts.append(
                "<details class='nested'><summary>步骤执行轨迹（"
                f"{len(entry.steps)} 步）</summary><table class='sub-table'><thead><tr>"
                "<th>步骤</th><th>读写</th><th>状态</th><th>耗时</th><th>详情</th></tr></thead>"
                f"<tbody>{s_rows}</tbody></table></details>"
            )
        if entry.details:
            pretty = json.dumps(entry.details, ensure_ascii=False, indent=2)
            detail_parts.append(
                f"<details class='nested'><summary>领域扩展详情</summary><pre class='json-pre'>{_esc(pretty)}</pre></details>"
            )
        if entry.artifacts:
            art_items = " ".join(
                f"<span class='meta-pill'><b>{_esc(k)}</b>: <code>{_esc(v)}</code></span>"
                for k, v in entry.artifacts.items()
            )
            detail_parts.append(f"<div class='pill-row'>产物：{art_items}</div>")

        drawer_inner = "".join(detail_parts) or "<p class='muted'>无额外明细。</p>"
        code_badges = " ".join(f"<code class='code-sm'>{_esc(cd)}</code>" for cd in codes[:3])
        if len(codes) > 3:
            code_badges += f" <span class='muted'>+{len(codes) - 3}</span>"

        code_cell = code_badges if code_badges else "<span class='muted'>-</span>"
        rows_html.append(
            f"<tr class='entry-row st-{_esc(entry.status)}' data-idx='{idx}' data-status='{_esc(entry.status)}' "
            f"data-channel='{_esc(channel_key)}' data-category='{_esc(entry.category)}' "
            f"data-codes='{_esc(' '.join(codes).lower())}' data-search='{_esc(search_blob)}'>"
            f"<td><button type='button' class='expand-btn' data-toggle='{idx}' aria-expanded='false'>▸</button> "
            f"<code>{_esc(ident)}</code></td>"
            f"<td><span class='st-badge st-{_esc(entry.status)}'>{_esc(_STATUS_LABELS[entry.status])}</span></td>"
            f"<td><span class='ch-tag'>{_esc(channel_key)}</span></td>"
            f"<td><div class='row-title'>{_esc(entry.title)}</div><div class='row-cat'>{_esc(entry.category)}</div></td>"
            f"<td class='mono-cell'>{_esc(id_summary)}</td>"
            f"<td>{code_cell}</td>"
            f"<td class='num-cell'>{entry.duration_ms / 1000.0:.2f}s</td>"
            f"</tr>"
            f"<tr class='drawer-row' data-drawer='{idx}' hidden><td colspan='7'><div class='drawer-box'>{drawer_inner}</div></td></tr>"
        )

    unexec_html = ""
    if report.unexecuted_notes:
        u_rows = "".join(
            f"<tr><td><code>{_esc(r['id'])}</code></td><td>{_esc(r['status'])}</td>"
            f"<td>{_esc(r['channel'])}</td><td>{_esc(r['title'])}</td><td>{_esc(r['reason'])}</td></tr>"
            for r in report.unexecuted_notes
        )
        unexec_html = (
            "<section class='card'><h2>未执行与跳过项（诚实覆盖边界）</h2>"
            "<table class='main-table'><thead><tr><th>标识</th><th>状态</th><th>通道</th><th>标题</th><th>原因</th></tr></thead>"
            f"<tbody>{u_rows}</tbody></table></section>"
        )

    exec_rows = "".join(
        f"<tr><td><code>{_esc(ex['executor_id'])}</code></td><td><code>{_esc(ex['capability'])}</code></td>"
        f"<td>{_esc(ex.get('version') or '-')}</td><td>{_esc(ex.get('mode') or '-')}</td>"
        f"<td>{_esc(ex.get('status') or '-')}</td><td>{float(ex.get('duration_ms', 0)) / 1000.0:.2f}s</td></tr>"
        for ex in report.executors
    )
    origins_html = "".join(
        f"<span class='meta-pill'><b>{_esc(k)}</b>: <code>{_esc(v)}</code></span>"
        for k, v in report.target_origins.items()
    ) or "<span class='muted'>纯离线 / 未连外部服务</span>"
    seeds_html = ", ".join(f"<code>{_esc(s)}</code>" for s in report.seeds) or "无"
    warn_html = (
        f"<div class='err-box'>脱敏提醒：{_esc('；'.join(report.redaction_warnings))}</div>"
        if report.redaction_warnings
        else "<span class='st-badge st-passed'>二次脱敏检查通过（0 敏感明文）</span>"
    )

    ch_opts = "".join(f"<option value='{_esc(ch)}'>{_esc(ch)}</option>" for ch in channel_options)
    cat_opts = "".join(f"<option value='{_esc(cat)}'>{_esc(cat)}</option>" for cat in category_options)

    payload_js = _safe_json_for_script({"copyAll": copy_all_md, "copyErr": copy_err_md})
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>测试结果报告 · {_esc(report.title)}</title>
<style>
:root {{
  --bg:#f5f7fb; --card:#ffffff; --text:#1e293b; --muted:#64748b; --line:#e2e8f0;
  --pass:#15803d; --pass-bg:#dcfce7; --fail:#b91c1c; --fail-bg:#fee2e2;
  --err:#9a3412; --err-bg:#ffedd5; --obs:#a16207; --obs-bg:#fef9c3;
  --skip:#475569; --skip-bg:#e2e8f0; --untest:#6d28d9; --untest-bg:#ede9fe;
  --accent:#2563eb;
}}
* {{ box-sizing:border-box; }}
body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif; background:var(--bg); color:var(--text); line-height:1.55; }}
.wrap {{ max-width:1320px; margin:0 auto; padding:24px 20px 56px; }}
.header {{ background:linear-gradient(135deg,#0f172a,#1e3a5f); color:#fff; border-radius:14px; padding:22px 26px; margin-bottom:18px; }}
.header h1 {{ margin:0 0 8px; font-size:22px; }}
.header-meta {{ display:flex; flex-wrap:wrap; gap:14px; font-size:13px; color:#cbd5e1; }}
.kpi-bar {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(130px,1fr)); gap:10px; margin-bottom:18px; }}
.kpi {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:12px 14px; cursor:pointer; text-align:left; transition:transform .12s,box-shadow .12s; }}
.kpi:hover {{ transform:translateY(-1px); box-shadow:0 4px 12px rgba(15,23,42,.08); }}
.kpi.active {{ outline:2px solid var(--accent); }}
.kpi .val {{ font-size:24px; font-weight:700; display:block; }}
.kpi .lbl {{ font-size:12px; color:var(--muted); }}
.kpi.k-pass .val {{ color:var(--pass); }} .kpi.k-fail .val {{ color:var(--fail); }}
.kpi.k-err .val {{ color:var(--err); }} .kpi.k-obs .val {{ color:var(--obs); }}
.kpi.k-skip .val {{ color:var(--skip); }} .kpi.k-untest .val {{ color:var(--untest); }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:18px 20px; margin-bottom:16px; }}
.card-head {{ display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:10px; margin-bottom:12px; }}
h2 {{ margin:0 0 12px; font-size:16px; }}
.card-head h2 {{ margin:0; }}
.btn {{ border:1px solid var(--line); background:#fff; color:var(--text); border-radius:8px; padding:6px 12px; font-size:13px; cursor:pointer; }}
.btn.primary {{ background:var(--accent); color:#fff; border-color:var(--accent); }}
.btn:hover {{ filter:brightness(.97); }}
.mini-btn {{ border:1px solid var(--line); background:#fff; border-radius:6px; padding:2px 8px; font-size:12px; cursor:pointer; margin-left:auto; }}
.finding-card {{ border:1px solid var(--line); border-left:4px solid var(--fail); border-radius:10px; padding:12px 14px; margin-bottom:10px; background:#fff; }}
.finding-card.sev-warning {{ border-left-color:var(--obs); }}
.finding-card.sev-info {{ border-left-color:var(--accent); }}
.finding-head {{ display:flex; flex-wrap:wrap; align-items:center; gap:8px; margin-bottom:6px; }}
.finding-msg {{ font-weight:600; margin-bottom:4px; }}
.finding-refs {{ font-size:12px; color:var(--muted); margin-top:4px; }}
.kv-diff {{ display:flex; flex-wrap:wrap; gap:16px; font-size:13px; margin:4px 0; }}
.hint {{ font-size:13px; color:#334155; background:#f8fafc; padding:6px 10px; border-radius:6px; margin-top:4px; }}
.badge,.st-badge {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:12px; font-weight:600; }}
.badge.sev-error {{ background:var(--fail-bg); color:var(--fail); }}
.badge.sev-warning {{ background:var(--obs-bg); color:var(--obs); }}
.badge.sev-info {{ background:#dbeafe; color:#1d4ed8; }}
.st-passed,.st-dry_run {{ background:var(--pass-bg); color:var(--pass); }}
.st-failed {{ background:var(--fail-bg); color:var(--fail); }}
.st-error {{ background:var(--err-bg); color:var(--err); }}
.st-observed {{ background:var(--obs-bg); color:var(--obs); }}
.st-skipped,.st-blocked {{ background:var(--skip-bg); color:var(--skip); }}
.st-untested {{ background:var(--untest-bg); color:var(--untest); }}
.code-tag,.code-sm {{ background:#f1f5f9; padding:2px 6px; border-radius:5px; font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; }}
.count-pill {{ background:#0f172a; color:#fff; border-radius:999px; padding:1px 8px; font-size:12px; }}
.source-tag,.ch-tag {{ background:#eff6ff; color:#1e40af; padding:2px 7px; border-radius:6px; font-size:12px; }}
.toolbar {{ display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin-bottom:12px; }}
.toolbar input,.toolbar select {{ border:1px solid var(--line); border-radius:8px; padding:7px 10px; font-size:13px; background:#fff; }}
.toolbar input {{ flex:1 1 240px; }}
.main-table,.sub-table {{ width:100%; border-collapse:collapse; font-size:13px; }}
.main-table th,.main-table td,.sub-table th,.sub-table td {{ border-bottom:1px solid var(--line); padding:9px 8px; text-align:left; vertical-align:top; }}
.main-table th,.sub-table th {{ background:#f8fafc; font-weight:600; color:#475569; }}
.row-title {{ font-weight:600; }} .row-cat {{ font-size:12px; color:var(--muted); }}
.mono-cell {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; word-break:break-all; }}
.num-cell {{ text-align:right; white-space:nowrap; }}
.expand-btn {{ border:none; background:transparent; cursor:pointer; font-size:13px; padding:0 4px; color:var(--muted); }}
.drawer-box {{ background:#f8fafc; border-radius:8px; padding:12px 14px; }}
.err-box {{ background:var(--err-bg); color:var(--err); padding:8px 10px; border-radius:8px; margin:6px 0; font-size:13px; }}
.pill-row {{ display:flex; flex-wrap:wrap; gap:8px; margin:8px 0; font-size:12px; }}
.meta-pill {{ background:#fff; border:1px solid var(--line); border-radius:6px; padding:3px 8px; }}
.json-pre {{ background:#0f172a; color:#e2e8f0; padding:10px 12px; border-radius:8px; overflow:auto; font-size:12px; max-height:280px; }}
.nested {{ margin-top:8px; }}
.muted {{ color:var(--muted); font-size:12px; }}
.toast {{ position:fixed; right:20px; bottom:20px; background:#0f172a; color:#fff; padding:10px 16px; border-radius:10px; font-size:13px; opacity:0; pointer-events:none; transition:opacity .2s; }}
.toast.show {{ opacity:1; }}
@media print {{
  body {{ background:#fff; }}
  .toolbar,.btn,.mini-btn,.expand-btn,.toast {{ display:none !important; }}
  .drawer-row {{ display:table-row !important; }}
  .entry-row {{ display:table-row !important; }}
}}
</style>
</head>
<body>
<div class="wrap">
  <header class="header">
    <h1>测试结果报告 · {_esc(report.title)}</h1>
    <div class="header-meta">
      <span>报告 ID：{_esc(report.report_id)}</span>
      <span>生成时间：{_esc(report.generated_at)}</span>
      <span>已执行 / 总计：{c.executed} / {c.total}（已执行通过率 {pass_rate}）</span>
      <span>总耗时：{report.total_duration_ms / 1000.0:.2f}s</span>
      {f'<span>关联需求：{_esc(report.requirement_id)}</span>' if report.requirement_id else ''}
    </div>
  </header>

  <section class="kpi-bar" aria-label="状态统计">
    <button type="button" class="kpi active" data-kpi="all"><span class="val">{c.total}</span><span class="lbl">全部条目（已执行 {c.executed}）</span></button>
    <button type="button" class="kpi k-pass" data-kpi="passed"><span class="val">{c.passed + c.dry_run}</span><span class="lbl">通过 / 预检（{c.passed} / {c.dry_run}）</span></button>
    <button type="button" class="kpi k-fail" data-kpi="failed"><span class="val">{c.failed}</span><span class="lbl">不通过（业务缺陷）</span></button>
    <button type="button" class="kpi k-err" data-kpi="error"><span class="val">{c.error}</span><span class="lbl">执行异常</span></button>
    <button type="button" class="kpi k-obs" data-kpi="observed"><span class="val">{c.observed}</span><span class="lbl">观察项</span></button>
    <button type="button" class="kpi k-skip" data-kpi="skipped_blocked"><span class="val">{c.skipped + c.blocked}</span><span class="lbl">跳过 / 阻塞</span></button>
    <button type="button" class="kpi k-untest" data-kpi="untested"><span class="val">{c.untested}</span><span class="lbl">未测</span></button>
  </section>

  <section class="card">
    <div class="card-head">
      <h2>缺陷与观察项聚合（{len(report.finding_groups)} 类）</h2>
      <div>
        <button type="button" class="btn primary" id="copyAllBtn">一键复制缺陷摘要（MD）</button>
        <button type="button" class="btn" id="copyErrBtn">仅复制 Error</button>
      </div>
    </div>
    {"".join(finding_cards_html) if finding_cards_html else "<p class='muted'>本次执行未发现业务缺陷、执行异常或观察项。</p>"}
  </section>

  <section class="card">
    <div class="card-head">
      <h2>逐项执行明细（<span id="visibleCount">{len(report.entries)}</span> / {len(report.entries)}）</h2>
      <div>
        <button type="button" class="btn" id="expandAllBtn">全部展开</button>
        <button type="button" class="btn" id="collapseAllBtn">全部收起</button>
        <button type="button" class="btn" id="resetFilterBtn">重置筛选</button>
      </div>
    </div>
    <div class="toolbar">
      <input id="searchInput" type="search" placeholder="搜索 @SCN-*、订单号、问诊号、错误码或标题...">
      <select id="statusSelect">
        <option value="all">全部状态</option>
        <option value="failed">不通过</option>
        <option value="error">执行异常</option>
        <option value="observed">观察项</option>
        <option value="passed">通过 / 预检</option>
        <option value="skipped_blocked">跳过 / 阻塞</option>
        <option value="untested">未测</option>
      </select>
      <select id="channelSelect"><option value="all">全部通道</option>{ch_opts}</select>
      <select id="categorySelect"><option value="all">全部分类</option>{cat_opts}</select>
    </div>
    <table class="main-table">
      <thead>
        <tr>
          <th style="width:18%">标识</th>
          <th style="width:10%">结论</th>
          <th style="width:13%">通道</th>
          <th style="width:24%">标题与分类</th>
          <th style="width:18%">关键单号</th>
          <th style="width:11%">错误码</th>
          <th style="width:6%;text-align:right">耗时</th>
        </tr>
      </thead>
      <tbody id="entriesBody">{"".join(rows_html)}</tbody>
    </table>
  </section>

  {unexec_html}

  <section class="card">
    <h2>附录 · 执行环境与安全追溯</h2>
    <div class="pill-row">{warn_html}</div>
    <div class="pill-row"><b>目标环境</b>：{origins_html}</div>
    <div class="pill-row"><b>随机种子</b>：{seeds_html}</div>
    {f'<table class="sub-table"><thead><tr><th>执行器</th><th>能力</th><th>版本</th><th>模式</th><th>结果</th><th>耗时</th></tr></thead><tbody>{exec_rows}</tbody></table>' if exec_rows else '<p class="muted">本次未调用外部执行器。</p>'}
  </section>
</div>
<div class="toast" id="toast">已复制到剪贴板</div>
<script>
const REPORT_COPY = {payload_js};
(function() {{
  const searchInput = document.getElementById("searchInput");
  const statusSelect = document.getElementById("statusSelect");
  const channelSelect = document.getElementById("channelSelect");
  const categorySelect = document.getElementById("categorySelect");
  const visibleCount = document.getElementById("visibleCount");
  const toast = document.getElementById("toast");
  const entryRows = Array.from(document.querySelectorAll(".entry-row"));
  const kpiBtns = Array.from(document.querySelectorAll(".kpi"));

  function showToast(msg) {{
    toast.textContent = msg;
    toast.classList.add("show");
    setTimeout(function() {{ toast.classList.remove("show"); }}, 1800);
  }}

  function copyText(text) {{
    if (navigator.clipboard && window.isSecureContext) {{
      navigator.clipboard.writeText(text).then(function() {{ showToast("已复制到剪贴板"); }}).catch(function() {{ fallbackCopy(text); }});
      return;
    }}
    fallbackCopy(text);
  }}

  function fallbackCopy(text) {{
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {{ document.execCommand("copy"); showToast("已复制到剪贴板"); }}
    catch (e) {{ showToast("复制失败，请手动选中复制"); }}
    document.body.removeChild(ta);
  }}

  function matchesStatus(rowStatus, filterVal) {{
    if (filterVal === "all") return true;
    if (filterVal === "passed") return rowStatus === "passed" || rowStatus === "dry_run";
    if (filterVal === "skipped_blocked") return rowStatus === "skipped" || rowStatus === "blocked";
    return rowStatus === filterVal;
  }}

  function applyFilters() {{
    const kw = (searchInput.value || "").trim().toLowerCase();
    const st = statusSelect.value;
    const ch = channelSelect.value;
    const cat = categorySelect.value;
    let shown = 0;
    entryRows.forEach(function(row) {{
      const ok = matchesStatus(row.dataset.status, st)
        && (ch === "all" || row.dataset.channel === ch)
        && (cat === "all" || row.dataset.category === cat)
        && (!kw || (row.dataset.search || "").indexOf(kw) !== -1);
      row.hidden = !ok;
      const drawer = document.querySelector('.drawer-row[data-drawer="' + row.dataset.idx + '"]');
      if (drawer && !ok) drawer.hidden = true;
      if (ok) shown += 1;
    }});
    visibleCount.textContent = String(shown);
    kpiBtns.forEach(function(b) {{ b.classList.toggle("active", b.dataset.kpi === st); }});
  }}

  kpiBtns.forEach(function(btn) {{
    btn.addEventListener("click", function() {{
      statusSelect.value = btn.dataset.kpi;
      applyFilters();
    }});
  }});

  document.querySelectorAll("[data-filter-code]").forEach(function(btn) {{
    btn.addEventListener("click", function() {{
      statusSelect.value = "all";
      searchInput.value = btn.dataset.filterCode;
      applyFilters();
      document.getElementById("entriesBody").scrollIntoView({{ behavior: "smooth", block: "start" }});
    }});
  }});

  document.querySelectorAll("[data-toggle]").forEach(function(btn) {{
    btn.addEventListener("click", function() {{
      const idx = btn.dataset.toggle;
      const drawer = document.querySelector('.drawer-row[data-drawer="' + idx + '"]');
      if (!drawer) return;
      const open = drawer.hidden;
      drawer.hidden = !open;
      btn.textContent = open ? "▾" : "▸";
      btn.setAttribute("aria-expanded", String(open));
    }});
  }});

  document.getElementById("expandAllBtn").addEventListener("click", function() {{
    entryRows.forEach(function(row) {{
      if (row.hidden) return;
      const drawer = document.querySelector('.drawer-row[data-drawer="' + row.dataset.idx + '"]');
      const btn = row.querySelector(".expand-btn");
      if (drawer) drawer.hidden = false;
      if (btn) {{ btn.textContent = "▾"; btn.setAttribute("aria-expanded", "true"); }}
    }});
  }});

  document.getElementById("collapseAllBtn").addEventListener("click", function() {{
    document.querySelectorAll(".drawer-row").forEach(function(d) {{ d.hidden = true; }});
    document.querySelectorAll(".expand-btn").forEach(function(b) {{ b.textContent = "▸"; b.setAttribute("aria-expanded", "false"); }});
  }});

  document.getElementById("resetFilterBtn").addEventListener("click", function() {{
    searchInput.value = "";
    statusSelect.value = "all";
    channelSelect.value = "all";
    categorySelect.value = "all";
    applyFilters();
  }});

  searchInput.addEventListener("input", applyFilters);
  statusSelect.addEventListener("change", applyFilters);
  channelSelect.addEventListener("change", applyFilters);
  categorySelect.addEventListener("change", applyFilters);
  document.getElementById("copyAllBtn").addEventListener("click", function() {{ copyText(REPORT_COPY.copyAll); }});
  document.getElementById("copyErrBtn").addEventListener("click", function() {{ copyText(REPORT_COPY.copyErr); }});
}})();
</script>
</body>
</html>
"""


def write_report_bundle(
    report: UnifiedReport,
    *,
    output_dir: Path,
    stem: str,
) -> dict[str, str]:
    """Atomically write Out-of-Tree HTML, MD, and JSON report artifacts."""
    target_dir = output_dir.expanduser().resolve()
    require_external(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = "".join(ch if ch.isalnum() or ch in {"-", "_"} or "\u4e00" <= ch <= "\u9fff" else "-" for ch in stem).strip("-") or "test-report"

    html_path = target_dir / f"{safe_stem}.html"
    md_path = target_dir / f"{safe_stem}.md"
    json_path = target_dir / f"{safe_stem}.json"
    written = {
        "html": str(html_path),
        "md": str(md_path),
        "json": str(json_path),
    }
    final_report = report.model_copy(update={"artifacts": {**report.artifacts, **written}})
    atomic_write_text(html_path, render_report_html(final_report))
    atomic_write_text(md_path, render_report_markdown(final_report))
    atomic_write_text(json_path, final_report.model_dump_json(indent=2) + "\n")
    return written
