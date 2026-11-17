"""Turn Charles HAR / JSON-session exports into a redacted interface list.

Read only: nothing is replayed, and hosts are recorded as clues, not as
authorized test environments.
"""

from __future__ import annotations

import base64
import binascii
from collections import Counter
import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlsplit


MAX_ENTRIES = 5000
MAX_BODY = 3000
STATIC_SUFFIXES = (".js", ".css", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico",
                   ".woff", ".woff2", ".ttf", ".otf", ".map", ".mp4", ".mp3")
SENSITIVE_PARTS = ("auth", "cookie", "token", "session", "secret", "sign", "ticket", "passport",
                   "jwt", "password", "passwd", "apikey", "api-key", "api_key", "credential")
MASK = "***REDACTED***"


def is_capture(value: object) -> str | None:
    """Detect HAR (`log.entries`) or Charles JSON session (list of transactions)."""
    if isinstance(value, dict) and isinstance(value.get("log"), dict) and isinstance(value["log"].get("entries"), list):
        return "HAR"
    if isinstance(value, list) and value and all(isinstance(item, dict) for item in value[:20]) \
            and all({"method", "host"} <= item.keys() for item in value[:20]):
        return "Charles JSON 会话"
    return None


def _sensitive(name: str) -> bool:
    lowered = name.lower()
    return any(part in lowered for part in SENSITIVE_PARTS)


def _headers(items: object) -> list[tuple[str, str]]:
    result = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and not item["name"].startswith(":"):
            result.append((item["name"], str(item.get("value", ""))))
    return result


def _decode_body(text: object, encoding: object) -> str | None:
    if not isinstance(text, str):
        return None
    if isinstance(encoding, str) and encoding.lower() == "base64" or encoding is True:
        try:
            raw = base64.b64decode(text, validate=False)
        except (binascii.Error, ValueError):
            return "<编码内容无法解码>"
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return f"<二进制内容，{len(raw)} 字节>"
    return text


def _entries(kind: str, value: Any) -> list[dict[str, Any]]:
    entries = []
    if kind == "HAR":
        for item in value["log"]["entries"][:MAX_ENTRIES]:
            request, response = item.get("request") or {}, item.get("response") or {}
            parts = urlsplit(str(request.get("url", "")))
            post, content = request.get("postData") or {}, response.get("content") or {}
            entries.append({
                "method": str(request.get("method", "")).upper(), "host": parts.hostname or "",
                "path": parts.path or "/", "query": parse_qsl(parts.query, keep_blank_values=True),
                "request_headers": _headers(request.get("headers")),
                "request_type": str(post.get("mimeType", "")), "request_body": _decode_body(post.get("text"), None),
                "status": response.get("status"), "response_type": str(content.get("mimeType", "")),
                "response_body": _decode_body(content.get("text"), content.get("encoding")),
            })
    else:
        for item in value[:MAX_ENTRIES]:
            request, response = item.get("request") or {}, item.get("response") or {}
            request_body, response_body = request.get("body") or {}, response.get("body") or {}
            entries.append({
                "method": str(item.get("method", "")).upper(), "host": str(item.get("host", "")),
                "path": str(item.get("path") or "/"), "query": parse_qsl(str(item.get("query") or ""), keep_blank_values=True),
                "request_headers": _headers((request.get("header") or {}).get("headers")),
                "request_type": str(request.get("mimeType", "")),
                "request_body": _decode_body(request_body.get("text"), request_body.get("encoding") or request_body.get("encoded")),
                "status": response.get("status"), "response_type": str(response.get("mimeType", "")),
                "response_body": _decode_body(response_body.get("text"), response_body.get("encoding") or response_body.get("encoded")),
            })
    return entries


def _group_path(path: str) -> str:
    return "/".join(
        "{id}" if re.fullmatch(r"\d{4,}|[0-9a-fA-F-]{24,}", segment) else segment
        for segment in path.split("/")
    )


def _body(text: str | None, media: str, safe) -> tuple[str, str]:
    if text is None or not text.strip():
        return "", ""
    stripped = text.strip()
    if stripped[:1] in "[{":
        try:
            rendered = json.dumps(safe(json.loads(stripped)), ensure_ascii=False, indent=2)
            language = "json"
        except json.JSONDecodeError:
            rendered, language = str(safe(stripped)), "text"
    elif "x-www-form-urlencoded" in media.lower():
        pairs = parse_qsl(stripped, keep_blank_values=True)
        rendered = json.dumps(safe({key: MASK if _sensitive(key) else item for key, item in pairs}), ensure_ascii=False, indent=2)
        language = "json"
    else:
        rendered, language = str(safe(stripped)), "text"
    if len(rendered) > MAX_BODY:
        rendered = rendered[:MAX_BODY] + f"\n…（已截断，原长 {len(rendered)} 字符）"
    return rendered, language


def render(kind: str, value: Any, safe) -> tuple[str, list[str]]:
    """Return the Markdown interface list and short notes."""
    entries = _entries(kind, value)
    static = [entry for entry in entries if entry["method"] == "CONNECT" or entry["path"].lower().endswith(STATIC_SUFFIXES)
              or entry["response_type"].lower().startswith(("image/", "font/", "video/", "audio/"))]
    calls = [entry for entry in entries if entry not in static]
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for entry in calls:
        groups.setdefault((entry["method"], _group_path(entry["path"])), []).append(entry)
    total = len(value["log"]["entries"]) if kind == "HAR" else len(value)
    lines = [
        f"# 抓包接口清单（{kind}）", "",
        f"共 {total} 条请求，整理出 {len(groups)} 个接口，跳过 {len(static)} 条静态资源或隧道请求。",
        "抓包中的地址只是线索，不代表已授权的测试环境；工具只读取，没有重放任何请求。鉴权头、Cookie、签名和令牌类字段已脱敏。", "",
    ]
    for number, ((method, path), items) in enumerate(sorted(groups.items()), 1):
        sample = next((item for item in items if item["response_body"]), items[0])
        statuses = Counter(str(item["status"]) for item in items)
        lines += [f"## {number}. {method} {path}", ""]
        lines.append("- 主机（线索）：" + "、".join(sorted({str(safe(item["host"])) for item in items if item["host"]})))
        lines.append(f"- 出现次数：{len(items)}；状态码：" + "、".join(f"{code}×{count}" for code, count in sorted(statuses.items())))
        keys = sorted({key for item in items for key, _ in item["query"]})
        if keys:
            lines.append("- 查询参数：" + "、".join(keys))
            lines.append("- 查询样例：" + ", ".join(
                f"{key}={MASK if _sensitive(key) else safe({key: item}).popitem()[1]}" for key, item in sample["query"]))
        headers = [f"  - {name}: {MASK if _sensitive(name) else safe({name: item}).popitem()[1]}"
                   for name, item in sample["request_headers"]]
        if headers:
            lines += ["- 请求头："] + headers[:30]
        request, language = _body(sample["request_body"], sample["request_type"], safe)
        if request:
            lines += ["- 请求体样例：", "", f"```{language}", request, "```"]
        response, language = _body(sample["response_body"], sample["response_type"], safe)
        if response:
            lines += [f"- 返回样例（状态码 {sample['status']}）：", "", f"```{language}", response, "```"]
        lines.append("")
    notes = [f"抓包整理出 {len(groups)} 个接口，未重放任何请求；地址只作为线索。"]
    if len(entries) < total:
        notes.append(f"抓包超过 {MAX_ENTRIES} 条请求，只整理了前 {MAX_ENTRIES} 条。")
    return "\n".join(lines), notes
