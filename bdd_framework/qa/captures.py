"""Turn Charles HAR / JSON-session exports into a redacted interface list.

Read only: nothing is replayed, and hosts are recorded as clues, not as
authorized test environments.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from collections import Counter
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from bdd_framework.config.redaction import REDACTED, is_sensitive_key

MAX_ENTRIES = 5000
MAX_BODY = 3000
STATIC_SUFFIXES = (
    ".js", ".css", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico",
    ".woff", ".woff2", ".ttf", ".otf", ".map", ".mp4", ".mp3",
)
SAFE_HEADER_VALUES = frozenset({"content-type", "accept"})
MASK = REDACTED
_MULTIPART_NAME_PATTERN = re.compile(r'(?i)\bname=(?:"([^"]+)"|\'([^\']+)\'|([^\s;]+))')
_XML_ELEMENT_PATTERN = re.compile(
    r"(?s)(<(?P<tag>[A-Za-z0-9_.:-]+)(?P<attrs>[^>]*)>)(?P<value>[^<>]*?)(</(?P=tag)>)"
)
_XML_ATTR_PATTERN = re.compile(
    r"""(?P<prefix>\b(?P<name>[A-Za-z0-9_.:-]+)\s*=\s*)(?P<quote>["'])(?P<value>.*?)(?P=quote)"""
)


def is_capture(value: object) -> str | None:
    """Detect HAR (`log.entries`) or Charles JSON session (list of transactions)."""
    if isinstance(value, dict) and isinstance(value.get("log"), dict) and isinstance(value["log"].get("entries"), list):
        return "HAR"
    if isinstance(value, list) and value and all(isinstance(item, dict) for item in value[:20]) \
            and all({"method", "host"} <= item.keys() for item in value[:20]):
        return "Charles JSON 会话"
    return None


def _headers(items: object) -> list[tuple[str, str]]:
    result = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and not item["name"].startswith(":"):
            result.append((item["name"], str(item.get("value", ""))))
    return result


def _decode_body(text: object, encoding: object, media: str = "") -> str | None:
    if not isinstance(text, str):
        return None
    if isinstance(encoding, str) and encoding.lower() == "base64" or encoding is True:
        try:
            raw = base64.b64decode(text, validate=False)
        except (binascii.Error, ValueError):
            return "<编码内容无法解码>"
        charsets = ["utf-8"]
        charset_match = re.search(r"(?i)charset=([A-Za-z0-9._-]+)", media)
        if charset_match:
            charsets.insert(0, charset_match.group(1))
        charsets.append("gb18030")
        for codec in dict.fromkeys(charsets):
            try:
                return raw.decode(codec)
            except (LookupError, UnicodeDecodeError):
                continue
        return f"<二进制内容，{len(raw)} 字节>"
    return text


def _clean_path(path: str) -> str:
    """Strip matrix parameters (e.g. ;jsessionid=...) from URL paths."""
    cleaned = re.sub(r";[^/]*", "", path or "/")
    return cleaned or "/"


def _entries(kind: str, value: Any) -> tuple[list[dict[str, Any]], int]:
    entries = []
    malformed = 0
    if kind == "HAR":
        for item in value["log"]["entries"][:MAX_ENTRIES]:
            if not isinstance(item, dict):
                malformed += 1
                continue
            request, response = item.get("request"), item.get("response")
            if not isinstance(request, dict) or (response is not None and not isinstance(response, dict)):
                malformed += 1
                continue
            response = response or {}
            try:
                parts = urlsplit(str(request.get("url", "")))
            except ValueError:
                malformed += 1
                continue
            raw_post = request.get("postData")
            post: dict[str, Any] = raw_post if isinstance(raw_post, dict) else {}
            raw_content = response.get("content")
            content: dict[str, Any] = raw_content if isinstance(raw_content, dict) else {}
            request_type = str(post.get("mimeType", ""))
            response_type = str(content.get("mimeType", ""))
            entries.append({
                "method": str(request.get("method", "")).upper(),
                "host": parts.hostname or "",
                "path": _clean_path(parts.path or "/"),
                "query": parse_qsl(parts.query, keep_blank_values=True),
                "request_headers": _headers(request.get("headers")),
                "request_type": request_type,
                "request_body": _decode_body(post.get("text"), None, request_type),
                "status": response.get("status"),
                "response_type": response_type,
                "response_body": _decode_body(content.get("text"), content.get("encoding"), response_type),
            })
    else:
        for item in value[:MAX_ENTRIES]:
            if not isinstance(item, dict):
                malformed += 1
                continue
            raw_req = item.get("request")
            chls_req: dict[str, Any] = raw_req if isinstance(raw_req, dict) else {}
            raw_resp = item.get("response")
            chls_resp: dict[str, Any] = raw_resp if isinstance(raw_resp, dict) else {}
            raw_req_body = chls_req.get("body")
            request_body: dict[str, Any] = raw_req_body if isinstance(raw_req_body, dict) else {}
            raw_resp_body = chls_resp.get("body")
            response_body: dict[str, Any] = raw_resp_body if isinstance(raw_resp_body, dict) else {}
            raw_req_hdr = chls_req.get("header")
            request_header: dict[str, Any] = raw_req_hdr if isinstance(raw_req_hdr, dict) else {}
            request_type = str(chls_req.get("mimeType", ""))
            response_type = str(chls_resp.get("mimeType", ""))
            entries.append({
                "method": str(item.get("method", "")).upper(),
                "host": str(item.get("host", "")),
                "path": _clean_path(str(item.get("path") or "/")),
                "query": parse_qsl(str(item.get("query") or ""), keep_blank_values=True),
                "request_headers": _headers(request_header.get("headers")),
                "request_type": request_type,
                "request_body": _decode_body(
                    request_body.get("text"),
                    request_body.get("encoding") or request_body.get("encoded"),
                    request_type,
                ),
                "status": chls_resp.get("status"),
                "response_type": response_type,
                "response_body": _decode_body(
                    response_body.get("text"),
                    response_body.get("encoding") or response_body.get("encoded"),
                    response_type,
                ),
            })
    return entries, malformed


def _group_path(path: str) -> str:
    def normalize_segment(segment: str) -> str:
        if not segment:
            return segment
        if re.fullmatch(r"\d+", segment):
            return "{id}"
        hex_only = segment.replace("-", "")
        if len(segment) >= 24 and len(hex_only) >= 16 and re.fullmatch(r"[0-9a-fA-F-]+", segment):
            return "{id}"
        return segment

    return "/".join(normalize_segment(segment) for segment in path.split("/"))


def _redact_multipart(text: str, safe) -> str:
    lines = text.splitlines(keepends=True)
    if not lines:
        return str(safe(text))
    boundary = lines[0].strip()
    if not boundary.startswith("--"):
        return str(safe(text))
    parts = text.split(boundary)
    redacted_parts = [parts[0]]
    for part in parts[1:]:
        if part.startswith("--") or not part.strip():
            redacted_parts.append(part)
            continue
        sep = "\r\n\r\n" if "\r\n\r\n" in part else "\n\n" if "\n\n" in part else ""
        if not sep:
            redacted_parts.append(str(safe(part)))
            continue
        head, body = part.split(sep, 1)
        match = _MULTIPART_NAME_PATTERN.search(head)
        field = next((group for group in match.groups() if group), "") if match else ""
        if field and is_sensitive_key(field):
            newline = "\r\n" if body.endswith("\r\n") else "\n" if body.endswith("\n") else ""
            redacted_parts.append(f"{head}{sep}{MASK}{newline}")
        else:
            redacted_parts.append(f"{head}{sep}{safe(body)}")
    return boundary.join(redacted_parts)


def _redact_xml(text: str, safe) -> str:
    def replace_attr(match: re.Match[str]) -> str:
        local = match.group("name").rsplit(":", 1)[-1]
        if is_sensitive_key(local):
            return f"{match.group('prefix')}{match.group('quote')}{MASK}{match.group('quote')}"
        return match.group(0)

    def replace_element(match: re.Match[str]) -> str:
        local = match.group("tag").rsplit(":", 1)[-1]
        attrs = _XML_ATTR_PATTERN.sub(replace_attr, match.group("attrs"))
        value = MASK if is_sensitive_key(local) and match.group("value").strip() else str(safe(match.group("value")))
        return f"<{match.group('tag')}{attrs}>{value}</{match.group('tag')}>"

    result = _XML_ELEMENT_PATTERN.sub(replace_element, text)
    return str(safe(_XML_ATTR_PATTERN.sub(replace_attr, result)))


def _body(text: str | None, media: str, safe) -> tuple[str, str]:
    if text is None or not text.strip():
        return "", ""
    stripped = text.strip()
    lowered_media = media.lower()
    if stripped[:1] in "[{":
        try:
            rendered = json.dumps(safe(json.loads(stripped)), ensure_ascii=False, indent=2)
            language = "json"
        except json.JSONDecodeError:
            rendered, language = str(safe(stripped)), "text"
    elif "x-www-form-urlencoded" in lowered_media:
        pairs = parse_qsl(stripped, keep_blank_values=True)
        rendered = json.dumps(
            safe({key: MASK if is_sensitive_key(key) else item for key, item in pairs}),
            ensure_ascii=False,
            indent=2,
        )
        language = "json"
    elif "multipart/form-data" in lowered_media or stripped.startswith("--"):
        rendered, language = _redact_multipart(stripped, safe), "text"
    elif "xml" in lowered_media or (stripped.startswith("<") and stripped.endswith(">")):
        rendered, language = _redact_xml(stripped, safe), "xml"
    else:
        rendered, language = str(safe(stripped)), "text"
    if len(rendered) > MAX_BODY:
        rendered = rendered[:MAX_BODY] + f"\n…（已截断，原长 {len(rendered)} 字符）"
    return rendered, language


def render(kind: str, value: Any, safe) -> tuple[str, list[str]]:
    """Return the Markdown interface list and short notes."""
    entries, malformed = _entries(kind, value)
    static = [
        entry for entry in entries
        if entry["method"] == "CONNECT"
        or entry["path"].lower().endswith(STATIC_SUFFIXES)
        or entry["response_type"].lower().startswith(("image/", "font/", "video/", "audio/"))
    ]
    calls = [entry for entry in entries if entry not in static]
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for entry in calls:
        groups.setdefault((entry["method"], _group_path(entry["path"])), []).append(entry)
    total = len(value["log"]["entries"]) if kind == "HAR" else len(value)
    lines = [
        f"# 抓包接口清单（{kind}）", "",
        f"共 {total} 条请求，整理出 {len(groups)} 个接口，跳过 {len(static)} 条静态资源或隧道请求。",
        "原始抓包只读不改；工具只读取，没有重放任何请求，主机地址只作为线索。请求头仅保留 Content-Type / Accept 的值，其余请求头与 Cookie、签名、票据和令牌类字段已统一脱敏。", "",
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
                f"{key}={MASK if is_sensitive_key(key) else safe({key: item}).popitem()[1]}"
                for key, item in sample["query"]
            ))
        headers = [
            f"  - {name}: {safe(item) if name.lower() in SAFE_HEADER_VALUES else MASK}"
            for name, item in sample["request_headers"]
        ]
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
    if malformed:
        notes.append(f"跳过了 {malformed} 条格式异常的抓包记录。")
    if len(entries) + malformed < total:
        notes.append(f"抓包超过 {MAX_ENTRIES} 条请求，只整理了前 {MAX_ENTRIES} 条。")
    return "\n".join(lines), notes
