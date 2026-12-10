"""Deterministic checks for design-state Gherkin inside draft details."""

from __future__ import annotations

from collections import Counter
import re

from bdd_framework.qa.config import QAError


SCOPE_TAGS = ("@api", "@api-indirect", "@e2e-pending", "@unresolved")
_OPEN_FENCE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})[ \t]*([A-Za-z0-9_-]*)(?:[ \t].*)?$")
LEAKS = (
    (re.compile(r"https?://\S+", re.I), "URL"),
    (re.compile(r"(?<![A-Za-z0-9_/])/(?:api|v\d+)/[\w{}./-]+", re.I), "接口路径"),
    (re.compile(r"(?i)(?<![A-Za-z0-9_])(?:GET|POST|PUT|PATCH|DELETE)\s+/[\w{}./-]*"), "HTTP 方法与路径"),
    (re.compile(r"\$(?:\.[\w\[\]*.]+|\[['\"][^'\"]+['\"]\])"), "JSONPath"),
    (re.compile(r"(?i)\boperation_?id\b"), "operationId"),
)


def _extract_gherkin_blocks(text: str) -> list[str]:
    """Extract ```gherkin / ~~~gherkin fenced blocks without breaking on indented DocStrings."""
    blocks: list[str] = []
    fence_char = ""
    fence_len = 0
    capturing = False
    current: list[str] = []
    for line in text.splitlines():
        if not fence_char:
            match = _OPEN_FENCE.match(line)
            if match:
                fence, info = match.group(1), match.group(2).lower()
                fence_char, fence_len = fence[0], len(fence)
                capturing = info in {"gherkin", "feature"}
                current = []
            continue
        close_pattern = rf"^[ ]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$"
        if re.match(close_pattern, line):
            if capturing:
                blocks.append("\n".join(current))
            fence_char, fence_len, capturing, current = "", 0, False, []
        elif capturing:
            current.append(line)
    return blocks


def _scenarios(children: list[dict], inherited: list[str]):
    for child in children:
        if "rule" in child:
            rule = child["rule"]
            yield from _scenarios(rule["children"], inherited + [tag["name"] for tag in rule.get("tags", [])])
        elif "scenario" in child:
            yield child["scenario"], inherited


def extract_scenarios(text: str) -> list[dict[str, object]]:
    """Extract parsed Scenario/Scenario Outline metadata from ```gherkin blocks."""
    try:
        from gherkin.parser import Parser
    except ImportError:  # pragma: no cover - core dependency
        raise QAError("缺少 gherkin-official 依赖，无法解析 Gherkin 场景。") from None
    blocks = _extract_gherkin_blocks(text)
    if not blocks:
        stripped = text.strip()
        if any(line.lstrip().startswith(("Feature:", "功能:", "# language:")) for line in stripped.splitlines()[:5]):
            blocks = [stripped]
    extracted: list[dict[str, object]] = []
    for block in blocks:
        try:
            document = Parser().parse(block)
        except Exception:
            continue
        feature = document.get("feature")
        if not feature:
            continue
        feature_name = str(feature.get("name") or "").strip()
        feature_tags = [tag["name"] for tag in feature.get("tags", [])]
        for child in feature.get("children", []):
            if "rule" in child:
                rule = child["rule"]
                rule_name = str(rule.get("name") or "").strip()
                rule_tags = feature_tags + [tag["name"] for tag in rule.get("tags", [])]
                for item in rule.get("children", []):
                    if "scenario" in item:
                        extracted.append(_scenario_record(item["scenario"], rule_tags, feature_name, rule_name))
            elif "scenario" in child:
                extracted.append(_scenario_record(child["scenario"], feature_tags, feature_name, ""))
    return extracted


def _scenario_record(
    scenario: dict[str, object],
    inherited_tags: list[str],
    feature_name: str,
    rule_name: str,
) -> dict[str, object]:
    own_tags = [tag["name"] for tag in scenario.get("tags", [])]  # type: ignore[union-attr]
    all_tags = inherited_tags + own_tags
    scn_ids = [tag for tag in own_tags if tag.startswith("@SCN-")]
    scopes = [tag for tag in all_tags if tag in SCOPE_TAGS]
    steps = [
        f"{str(step.get('keyword', '')).strip()} {str(step.get('text', '')).strip()}".strip()
        for step in scenario.get("steps", [])  # type: ignore[union-attr]
        if isinstance(step, dict)
    ]
    examples_count = 0
    for example in scenario.get("examples", []):  # type: ignore[union-attr]
        if isinstance(example, dict):
            examples_count += len(example.get("tableBody", []))
    return {
        "scenario_id": scn_ids[0] if scn_ids else "",
        "name": str(scenario.get("name") or "未命名场景").strip(),
        "scope": scopes[0] if scopes else "@unresolved",
        "feature": feature_name,
        "rule": rule_name,
        "tags": all_tags,
        "steps": steps,
        "examples_count": examples_count,
    }


def check_gherkin(text: str) -> list[str]:
    """Return summary lines; raise QAError listing every problem found."""
    try:
        from gherkin.parser import Parser
    except ImportError:  # pragma: no cover - core dependency
        raise QAError("缺少 gherkin-official 依赖，无法检查测试设计。") from None
    blocks = _extract_gherkin_blocks(text)
    if not blocks:
        raise QAError("测试设计草稿里没有 ```gherkin 代码块，请把设计态用例写成 Gherkin。")
    problems: list[str] = []
    ids: Counter[str] = Counter()
    scopes: Counter[str] = Counter()
    features = scenarios = 0
    for number, block in enumerate(blocks, 1):
        try:
            document = Parser().parse(block)
        except Exception as error:
            first = str(error).strip().splitlines()[0][:200] if str(error).strip() else "语法错误"
            problems.append(f"第 {number} 个代码块无法解析：{first}")
            continue
        feature = document.get("feature")
        if not feature:
            problems.append(f"第 {number} 个代码块没有 Feature。")
            continue
        features += 1
        feature_tags = [tag["name"] for tag in feature.get("tags", [])]
        block_scenarios = 0
        for scenario, inherited in _scenarios(feature["children"], feature_tags):
            block_scenarios += 1
            scenarios += 1
            own = [tag["name"] for tag in scenario.get("tags", [])]
            tags = inherited + own
            name = scenario.get("name") or "未命名场景"
            scn = [tag for tag in own if tag.startswith("@SCN-")]
            scope = [tag for tag in tags if tag in SCOPE_TAGS]
            if len(scn) != 1:
                problems.append(f"场景「{name}」需要且只能有一个 @SCN-* 标签，当前 {len(scn)} 个。")
            ids.update(scn)
            if len(scope) != 1:
                problems.append(f"场景「{name}」需要且只能有一个范围标签（{' '.join(SCOPE_TAGS)}），当前 {len(scope)} 个。")
            else:
                scopes[scope[0]] += 1
        if block_scenarios == 0:
            problems.append(f"第 {number} 个代码块没有场景（Scenario / Scenario Outline）。")
        for pattern, label in LEAKS:
            match = pattern.search(block)
            if match:
                problems.append(f"第 {number} 个代码块出现{label}「{match.group(0)[:60]}」；设计态 Gherkin 只写业务行为，接口细节放到接口检查。")
    problems += [f"@SCN 标签重复：{tag}（{count} 次）" for tag, count in sorted(ids.items()) if count > 1]
    if problems:
        shown = problems[:20] + ([f"另有 {len(problems) - 20} 处问题未列出。"] if len(problems) > 20 else [])
        raise QAError("测试设计未通过检查：\n- " + "\n- ".join(shown))
    distribution = "，".join(f"{tag} {scopes[tag]}" for tag in SCOPE_TAGS if scopes[tag])
    return [f"Gherkin 检查通过：{features} 个 Feature，{scenarios} 个场景，@SCN 无重复；范围分布：{distribution}。"]
