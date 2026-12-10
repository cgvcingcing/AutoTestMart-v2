"""Channel-3 manual execution checklist export and completion parser."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from bdd_framework.config.redaction import redact_data
from bdd_framework.qa.checks import extract_scenarios
from bdd_framework.qa.config import QAError, require_external
from bdd_framework.qa.contracts import ItemStatus, ResultFinding, ResultItem

CHECKLIST_MARKER = "<!-- qa-checklist:v1 -->"
_SCENARIO_HEADER_RE = re.compile(r"^##\s+(?:(?P<scn>@SCN-[A-Za-z0-9_-]+)\s*[·|｜:-]?\s*)?(?P<title>.+?)\s*$")
_CHECKED_BOX_RE = re.compile(r"\[[xX✓✔]\]\s*(通过|失败|阻塞|跳过|观察|passed|failed|blocked|skipped|observed)", re.IGNORECASE)
_STATUS_LINE_RE = re.compile(r"^(?:-\s*)?(?:状态|结论)\s*[:：]\s*(.+?)\s*$")
_NOTE_LINE_RE = re.compile(r"^(?:-\s*)?(?:单号或备注|单号/备注|备注|说明)\s*[:：]\s*(.*?)\s*$")
_ORDER_CODE_RE = re.compile(r"(?:订单号?|order_?code|单号)\s*[:：=]?\s*([A-Za-z0-9_-]{6,32})", re.IGNORECASE)

_STATUS_MAP: dict[str, ItemStatus] = {
    "通过": "passed",
    "passed": "passed",
    "pass": "passed",
    "ok": "passed",
    "失败": "failed",
    "不通过": "failed",
    "failed": "failed",
    "fail": "failed",
    "阻塞": "blocked",
    "blocked": "blocked",
    "跳过": "skipped",
    "skipped": "skipped",
    "skip": "skipped",
    "观察": "observed",
    "观察项": "observed",
    "observed": "observed",
}


def load_scenarios_from_file(path: Path) -> list[dict[str, Any]]:
    """Load `@SCN-*` scenarios from a Markdown, `.feature`, or draft JSON file."""
    resolved = path.expanduser().resolve()
    require_external(resolved)
    try:
        if resolved.stat().st_size > 2_000_000:
            raise QAError(f"场景文件过大：{resolved.name}")
        text = resolved.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        raise QAError(f"无法读取场景文件：{resolved}") from None
    if resolved.suffix.lower() == ".json":
        import json

        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            raise QAError(f"草稿 JSON 格式无效：{resolved.name}") from None
        if isinstance(payload, dict) and isinstance(payload.get("details"), str):
            text = payload["details"]
    scenarios = extract_scenarios(text)
    if not scenarios:
        raise QAError(f"未在 {resolved.name} 中找到有效的 Gherkin 场景。")
    return scenarios


def export_manual_checklist(
    scenarios: list[dict[str, Any]],
    *,
    title: str,
    requirement_id: str | None = None,
    only_scopes: set[str] | None = None,
) -> str:
    """Render a concise manual checklist designed to prevent execution drift."""
    selected = [
        item for item in scenarios
        if only_scopes is None or str(item.get("scope", "")) in only_scopes
    ]
    lines: list[str] = [
        f"# 人工执行清单 · {title}",
        "",
        CHECKLIST_MARKER,
    ]
    if requirement_id:
        lines.append(f"<!-- qa-requirement:{requirement_id} -->")
    lines.extend([
        "",
        "使用方式：在对应项的 `[ ]` 中填入 `x`（例如 `[x] 通过`），或在“单号或备注”行填写订单号、问诊单号或缺陷说明；未勾选的项将诚实统计为「未测」。",
        "",
    ])
    for idx, scenario in enumerate(selected, 1):
        scn_id = str(scenario.get("scenario_id") or f"MANUAL-{idx:03d}")
        name = str(scenario.get("name") or "未命名场景")
        scope = str(scenario.get("scope") or "@unresolved")
        feature = str(scenario.get("feature") or "")
        rule = str(scenario.get("rule") or "")
        steps = [str(s) for s in (scenario.get("steps") or [])]

        lines.append(f"## {scn_id} · {name}")
        meta_parts = [f"范围：`{scope}`"]
        if feature:
            meta_parts.append(f"模块：{feature}")
        if rule:
            meta_parts.append(f"规则：{rule}")
        lines.append("- " + " | ".join(meta_parts))
        if steps:
            lines.append("- 核心步骤：")
            for step in steps:
                lines.append(f"  - {step}")
        lines.append("- 状态：[ ] 通过  [ ] 失败  [ ] 阻塞  [ ] 跳过  [ ] 观察")
        lines.append("- 单号或备注：")
        lines.append("")
    if not selected:
        lines.append("当前没有需要人工执行的场景。")
        lines.append("")
    return str(redact_data("\n".join(lines)))


def _parse_status_text(raw: str) -> ItemStatus:
    checked = _CHECKED_BOX_RE.findall(raw)
    if len(checked) == 1:
        return _STATUS_MAP.get(checked[0].lower(), "untested")
    if len(checked) > 1:
        raise QAError(f"人工清单同一场景勾选了多个状态（{'、'.join(checked)}），请仅保留一个。")
    stripped = re.sub(r"\[[ \t]*\]\s*(?:通过|失败|阻塞|跳过|观察)", "", raw).strip()
    if not stripped:
        return "untested"
    for token, mapped in _STATUS_MAP.items():
        if stripped.lower() == token.lower() or stripped.startswith(token):
            return mapped
    return "untested"


def parse_manual_checklist(path: Path) -> list[ResultItem]:
    """Parse a user-filled manual execution checklist Markdown file into normalized ResultItems."""
    resolved = path.expanduser().resolve()
    require_external(resolved)
    try:
        if resolved.stat().st_size > 2_000_000:
            raise QAError(f"人工清单文件过大：{resolved.name}")
        text = resolved.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        raise QAError(f"无法读取人工清单文件：{resolved}") from None

    blocks: list[tuple[str, str, list[str]]] = []
    current_scn = ""
    current_title = ""
    current_lines: list[str] = []

    for line in text.splitlines():
        header = _SCENARIO_HEADER_RE.match(line)
        if header:
            if current_title:
                blocks.append((current_scn, current_title, current_lines))
            current_scn = (header.group("scn") or "").strip()
            current_title = header.group("title").strip()
            current_lines = []
        elif current_title:
            current_lines.append(line)
    if current_title:
        blocks.append((current_scn, current_title, current_lines))

    if not blocks:
        raise QAError(f"未在 {resolved.name} 中识别到有效的场景条目（需使用 `## @SCN-... · 标题` 分节）。")

    items: list[ResultItem] = []
    for idx, (scn_id, title, body_lines) in enumerate(blocks, 1):
        status: ItemStatus = "untested"
        notes: list[str] = []
        category = "人工执行清单"
        for line in body_lines:
            stripped = line.strip()
            if stripped.startswith("- 范围："):
                parts = [p.strip() for p in stripped[2:].split("|")]
                for part in parts:
                    if part.startswith("模块："):
                        category = part[3:].strip() or category
                continue
            status_match = _STATUS_LINE_RE.match(stripped)
            if status_match:
                status = _parse_status_text(status_match.group(1))
                continue
            note_match = _NOTE_LINE_RE.match(stripped)
            if note_match:
                val = note_match.group(1).strip()
                if val:
                    notes.append(val)

        note_text = str(redact_data("；".join(notes))) if notes else ""
        order_codes = list(dict.fromkeys(_ORDER_CODE_RE.findall(note_text)))
        identifiers: dict[str, Any] = {}
        if order_codes:
            identifiers["order_codes"] = order_codes

        findings: list[ResultFinding] = []
        if status == "failed":
            findings.append(
                ResultFinding(
                    code="MANUAL_CHECK_FAILED",
                    severity="error",
                    source="manual",
                    target=scn_id or f"MANUAL-{idx:03d}",
                    message=note_text or f"人工核对未通过：{title}",
                )
            )
        elif status == "observed":
            findings.append(
                ResultFinding(
                    code="MANUAL_OBSERVATION",
                    severity="warning",
                    source="manual",
                    target=scn_id or f"MANUAL-{idx:03d}",
                    message=note_text or f"人工核对标记为观察项：{title}",
                )
            )

        item_id = scn_id or f"MANUAL-{idx:03d}"
        items.append(
            ResultItem(
                item_id=item_id,
                scenario_id=scn_id or None,
                title=title,
                category=category,
                status=status,
                channel="manual",
                identifiers=identifiers,
                findings=findings,
                note=note_text,
            )
        )
    return items
