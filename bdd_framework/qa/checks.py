"""Deterministic checks for design-state Gherkin inside draft details."""

from __future__ import annotations

from collections import Counter
import re

from bdd_framework.qa.config import QAError


SCOPE_TAGS = ("@api", "@api-indirect", "@e2e-pending", "@unresolved")
BLOCK = re.compile(r"```(?:gherkin|feature)[^\n]*\n(.*?)```", re.S | re.I)
LEAKS = (
    (re.compile(r"https?://\S+"), "URL"),
    (re.compile(r"(?<![\w/])/(?:api|v\d+)/[\w{}./-]+"), "接口路径"),
    (re.compile(r"\b(?:GET|POST|PUT|PATCH|DELETE)\s+/"), "HTTP 方法与路径"),
    (re.compile(r"\$\.[\w\[\]*.]+"), "JSONPath"),
    (re.compile(r"(?i)\boperationId\b"), "operationId"),
)


def _scenarios(children: list[dict], inherited: list[str]):
    for child in children:
        if "rule" in child:
            rule = child["rule"]
            yield from _scenarios(rule["children"], inherited + [tag["name"] for tag in rule.get("tags", [])])
        elif "scenario" in child:
            yield child["scenario"], inherited


def check_gherkin(text: str) -> list[str]:
    """Return summary lines; raise QAError listing every problem found."""
    try:
        from gherkin.parser import Parser
    except ImportError:  # pragma: no cover - core dependency
        raise QAError("缺少 gherkin-official 依赖，无法检查测试设计。") from None
    blocks = BLOCK.findall(text)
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
        for scenario, inherited in _scenarios(feature["children"], feature_tags):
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
