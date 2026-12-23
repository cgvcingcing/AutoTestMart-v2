"""Read local materials without executing HTML, macros, or curl commands."""

from __future__ import annotations

import csv
import json
import os
import re
from collections import Counter
from hashlib import sha256
from html.parser import HTMLParser
from io import BytesIO, StringIO
from pathlib import Path
from time import perf_counter
from typing import Any, cast
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree
from zipfile import ZipFile

import yaml

from bdd_framework.config.models import RedactionConfig
from bdd_framework.config.redaction import REDACTED, is_sensitive_key, redact_data
from bdd_framework.qa.captures import SAFE_HEADER_VALUES, is_capture, render
from bdd_framework.qa.config import QAConfig, QAError, require_external
from bdd_framework.qa.models import GROUP_LABELS, Question, Source, Visual
from bdd_framework.qa.visuals import (
    MAX_IMAGE_BYTES,
    MAX_IMAGES,
    decode_data_uri,
    export_image,
    tile_image,
    write_bytes,
)

MAX_BYTES = 40_000_000
MAX_FILES = 200
MAX_TEXT = 20_000
REDACTION = RedactionConfig(max_text_length=4_000_000)
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff"}
IGNORED_DIRS = {".git", ".qa-agent", ".venv", "node_modules", "__pycache__"}
_CURL_COMMAND_PATTERN = re.compile(r"(?i)(?:^|[\s\"'`(])curl(?:\s|$)")
_CURL_LONG_AUTH_PATTERN = re.compile(
    r"(?i)(?<!\S)(?P<prefix>(?:--user|--cookie)(?:\s+|=))(?P<value>'[^']*'|\"[^\"]*\"|[^\s]+)"
)
_CURL_SHORT_AUTH_PATTERN = re.compile(
    r"(?i)(?<!\S)(?P<prefix>(?:-u|-b)(?:\s+|=))(?P<value>'[^']*'|\"[^\"]*\"|[^\s]+)"
)
_CURL_HEADER_PATTERN = re.compile(
    r"(?i)(?<!\S)(?P<flag>(?:--header|-H)(?:\s+|=))(?P<quote>['\"])(?P<content>[^'\"]*?)(?P=quote)"
)
_CURL_DATA_PATTERN = re.compile(
    r"(?i)(?<!\S)(?P<flag>(?:--data-raw|--data-binary|--data-urlencode|--data|-d)(?:\s+|=))"
    r"(?:(?P<quote>['\"])(?P<quoted>.*?)(?P=quote)|(?P<bare>[^\s]+))"
)


def _redact_curl_data(body: str) -> str:
    stripped = body.strip()
    if stripped[:1] in "{[":
        try:
            parsed = json.loads(stripped)
            return json.dumps(redact_data(parsed, config=REDACTION), ensure_ascii=False)
        except json.JSONDecodeError:
            return str(redact_data(body, config=REDACTION))
    if "=" in body:
        parts = []
        for token in body.split("&"):
            if "=" in token:
                key, value = token.split("=", 1)
                parts.append(f"{key}={REDACTED}" if is_sensitive_key(key) else f"{key}={redact_data(value, config=REDACTION)}")
            else:
                parts.append(str(redact_data(token, config=REDACTION)))
        return "&".join(parts)
    return str(redact_data(body, config=REDACTION))


def _redact_curl_text(text: str) -> str:
    text = _CURL_LONG_AUTH_PATTERN.sub(lambda match: match.group("prefix") + f"'{REDACTED}'", text)
    if not _CURL_COMMAND_PATTERN.search(text):
        return text
    text = _CURL_SHORT_AUTH_PATTERN.sub(lambda match: match.group("prefix") + f"'{REDACTED}'", text)

    def replace_header(match: re.Match[str]) -> str:
        name, sep, _ = match.group("content").partition(":")
        if sep and name.strip().lower() not in SAFE_HEADER_VALUES:
            return f"{match.group('flag')}{match.group('quote')}{name}: {REDACTED}{match.group('quote')}"
        return match.group(0)

    def replace_data(match: re.Match[str]) -> str:
        if match.group("quote") is not None:
            redacted = _redact_curl_data(match.group("quoted"))
            return f"{match.group('flag')}{match.group('quote')}{redacted}{match.group('quote')}"
        return f"{match.group('flag')}{_redact_curl_data(match.group('bare'))}"

    text = _CURL_HEADER_PATTERN.sub(replace_header, text)
    text = _CURL_DATA_PATTERN.sub(replace_data, text)
    return text


def safe(value: Any) -> Any:
    def visit(item: Any) -> Any:
        if isinstance(item, dict):
            return {key: visit(child) for key, child in item.items()}
        if isinstance(item, list):
            return [visit(child) for child in item]
        if isinstance(item, str):
            return _redact_curl_text(item)
        return item

    return redact_data(visit(value), config=REDACTION)


VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SKIPPED_TAGS = {"script", "style", "nav", "button", "noscript", "template", "footer", "svg", "head"}
SKIPPED_CLASSES = {"sidebar", "toc", "foot", "footer", "side-head", "side-foot", "hero-meta", "fl-badge"}
_HEAD_CLOSERS = {
    "body", "main", "article", "section", "header", "footer", "nav",
    "div", "p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table", "form",
}
_P_CLOSERS = {
    "address", "article", "aside", "blockquote", "div", "dl", "fieldset", "footer",
    "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "main", "nav",
    "ol", "p", "pre", "section", "table", "ul",
}


class HTMLText(HTMLParser):
    """Collect visible text and images, remembering whether they sit in article/main."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[tuple[str, bool]] = []
        self.parts: list[tuple[str, str, int | None]] = []
        self.images: list[tuple[str, str, str, str]] = []

    def _skipped(self) -> bool:
        return any(skip for _, skip in self.stack)

    def _scope(self) -> str:
        tags = {tag for tag, _ in self.stack}
        return "article" if "article" in tags else "main" if "main" in tags else "body"

    def _close_open(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                return

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _HEAD_CLOSERS and any(open_tag == "head" for open_tag, _ in self.stack):
            self._close_open("head")
        if tag in _P_CLOSERS and self.stack and self.stack[-1][0] == "p":
            self.stack.pop()
        if tag == "button" and any(open_tag == "button" for open_tag, _ in self.stack):
            self._close_open("button")
        values = dict(attrs)
        if tag == "img":
            if not self._skipped() and values.get("src"):
                alt = " ".join((values.get("alt") or "").split())[:200]
                near = next((text for _, text, image_no in reversed(self.parts) if image_no is None), "")
                self.images.append((values["src"] or "", alt, near[:80], self._scope()))
                self.parts.append((self._scope(), alt or "无替代文字", len(self.images)))
            return
        if tag in VOID_TAGS:
            return
        classes = set((values.get("class") or "").split())
        skip = tag in SKIPPED_TAGS or bool(classes & SKIPPED_CLASSES) or "hidden" in values or values.get("aria-hidden") == "true"
        self.stack.append((tag, skip))

    def handle_endtag(self, tag: str) -> None:
        self._close_open(tag)

    def handle_data(self, data: str) -> None:
        if not self._skipped() and data.strip():
            self.parts.append((self._scope(), " ".join(data.split()), None))

    def chosen(self) -> str:
        scopes = {scope for scope, _, _ in self.parts} | {image[3] for image in self.images}
        if "article" in scopes and "main" not in scopes:
            return "article"
        if "main" in scopes:
            return "main"
        return "body"


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeError:
            continue
    raise QAError("文本编码无法识别，请转换为 UTF-8。")


def _bounded_zip(raw: bytes) -> ZipFile:
    archive = ZipFile(BytesIO(raw))
    if sum(member.file_size for member in archive.infolist()) > 100_000_000:
        archive.close()
        raise QAError("文档解压后过大，本轮未读取。")
    return archive


def _extract_docx_text(document: ElementTree.Element) -> str:
    paragraphs: list[str] = []

    def walk(node: ElementTree.Element) -> None:
        if node.tag.endswith("}p"):
            chunks: list[str] = []

            def collect_runs(element: ElementTree.Element) -> None:
                if element.tag.endswith("}txbxContent"):
                    return
                if element.tag.endswith("}t"):
                    chunks.append(element.text or "")
                elif element.tag.endswith("}tab"):
                    chunks.append("\t")
                elif element.tag.endswith("}br") or element.tag.endswith("}cr"):
                    chunks.append("\n")
                for child in element:
                    collect_runs(child)

            collect_runs(node)
            paragraphs.append("".join(chunks))
            return
        for child in node:
            walk(child)

    walk(document)
    return "\n".join(paragraphs)


def _html(path: Path, raw: bytes, assets: Path | None, images: list[Visual], notes: list[str]) -> tuple[str, list[str]]:
    parser = HTMLText()
    parser.feed(_decode(raw))
    scope = parser.chosen()
    keep = (
        (lambda item: item == "article")
        if scope == "article"
        else (lambda item: item in {"article", "main"})
        if scope == "main"
        else (lambda item: True)
    )
    visuals: list[str] = []
    skipped: Counter[str] = Counter()
    numbering: dict[int, int] = {}
    for number, (source, alt, near, where) in enumerate(parser.images, 1):
        if not keep(where):
            continue
        numbering[number] = len(numbering) + 1
        index = numbering[number]
        parsed = urlsplit(source)
        if parsed.scheme == "data":
            if assets is None:
                skipped["内嵌图片未导出（缺少项目记录目录）"] += 1
                continue
            if len(images) >= MAX_IMAGES:
                skipped[f"超过 {MAX_IMAGES} 张的图片未导出"] += 1
                continue
            content, reason = decode_data_uri(source)
            if content is None:
                skipped[reason] += 1
                continue
            asset = export_image(content, assets)
        elif parsed.scheme or parsed.netloc:
            skipped["远程图片未下载，需要另存为本地图片或由交互端核对"] += 1
            continue
        else:
            if len(images) >= MAX_IMAGES:
                skipped[f"超过 {MAX_IMAGES} 张的图片未导出"] += 1
                continue
            local = (path.parent / unquote(parsed.path)).resolve()
            if not (local.is_relative_to(path.parent) and local.is_file() and local.suffix.lower() in IMAGE_SUFFIXES):
                skipped["本地图片无法安全读取，需要补充图片资料"] += 1
                continue
            require_external(local)
            if local.stat().st_size > MAX_IMAGE_BYTES:
                skipped["本地图片超过 20 MB，未导出"] += 1
                continue
            asset = export_image(local.read_bytes(), assets, fallback_ext=local.suffix) if assets is not None else local
        images.append(Visual(index=index, path=str(asset), alt=alt, near_text=near))
        visuals.append(str(asset))
    for reason, count in skipped.items():
        notes.append(f"{count} 张图片：{reason}。")
    text = []
    for where, part, image_no in parser.parts:
        if not keep(where):
            continue
        if image_no is not None:
            text.append(f"[图片 {numbering[image_no]:02d}：{part}]")
        else:
            text.append(part)
    if scope != "body":
        notes.append(f"只读取了正文区域（{scope}），已跳过目录、导航和页脚。")
    return "\n".join(text), visuals


def _extract(path: Path, raw: bytes, assets: Path | None = None, images: list[Visual] | None = None,
             derived: list[str] | None = None) -> tuple[str, list[str], list[str]]:
    suffix = path.suffix.lower()
    notes: list[str] = []
    visuals: list[str] = []
    images = [] if images is None else images
    derived = [] if derived is None else derived
    if suffix in {".html", ".htm"}:
        text, visuals = _html(path, raw, assets, images, notes)
        return text, visuals, notes
    if suffix in {".har", ".chlsj", ".json", ".yaml", ".yml"}:
        text = _decode(raw)
        try:
            value = yaml.safe_load(text) if suffix in {".yaml", ".yml"} else json.loads(text)
        except (json.JSONDecodeError, yaml.YAMLError):
            raise QAError("结构化资料格式错误，请检查文件内容。") from None
        kind = is_capture(value) if suffix in {".har", ".chlsj", ".json"} else None
        if kind is None and suffix in {".har", ".chlsj"}:
            raise QAError("抓包文件不是 HAR 或 Charles JSON 会话格式；请在 Charles 中用 File → Export Session 导出 HAR 或 JSON Session。")
        if kind is None:
            return json.dumps(safe(value), ensure_ascii=False, indent=2, default=str), visuals, notes
        listing, capture_notes = render(kind, value, safe)
        listing = str(safe(listing))
        notes += capture_notes
        if assets is not None:
            target = assets.parent / "derived" / f"{sha256(raw).hexdigest()[:20]}-接口清单.md"
            write_bytes(target, listing.encode("utf-8"))
            derived.append(str(target))
            if len(listing) > MAX_TEXT:
                notes.append("完整接口清单较长，已另存为派生文件。")
        return listing, visuals, notes
    if suffix in {".csv", ".tsv"}:
        reader = csv.reader(StringIO(_decode(raw)), delimiter="\t" if suffix == ".tsv" else ",")
        header = next(reader, [])
        if not header:
            raise QAError("表格没有表头或记录，请补充本次需要学习的样本。")
        preview = []
        rows = 0
        for row in reader:
            if rows < 10:
                preview.append([
                    safe({header[index] if index < len(header) else "value": value}).popitem()[1]
                    for index, value in enumerate(row)
                ])
            rows += 1
        notes.append(f"读取到 {rows} 行数据；预览只展示表头和前 10 行，第一行暂按表头处理。")
        if rows > 10:
            notes.append("这是样本预览，不能据此声明全部数据符合业务要求。")
        return json.dumps({"columns": header, "rows": preview}, ensure_ascii=False, indent=2), visuals, notes
    if suffix == ".docx":
        with _bounded_zip(raw) as archive:
            document = ElementTree.fromstring(archive.read("word/document.xml"))
            text = _extract_docx_text(document)
            if any(member.startswith("word/media/") for member in archive.namelist()):
                visuals.append(str(path))
                notes.append("Word 包含图片，文字提取不能代替图文核对。")
        return text, visuals, notes
    if suffix in {".xlsx", ".xlsm"}:
        with _bounded_zip(raw):
            pass
        try:
            from openpyxl import load_workbook
        except ImportError:
            raise QAError("读取 Excel 需要安装 excel 扩展；可暂时提供 CSV。") from None
        workbook = load_workbook(BytesIO(raw), read_only=True, data_only=False, keep_links=False)
        try:
            xlsx_preview: dict[str, Any] = {}
            for sheet in workbook.worksheets[:20]:
                sheet.reset_dimensions()
                sheet_rows = list(sheet.iter_rows(max_row=11, values_only=True))
                header = [str(value) for value in sheet_rows[0]] if sheet_rows else []
                xlsx_preview[sheet.title] = {"columns": header, "rows": [
                    [safe({header[index] if index < len(header) else f"col_{index}": value}).popitem()[1] for index, value in enumerate(row)]
                    for row in sheet_rows[1:]
                ]}
            notes.append("每张表预览前 11 行，最多 20 张表；公式按文本读取，不执行公式或宏。")
            return json.dumps(safe(xlsx_preview), ensure_ascii=False, indent=2, default=str), visuals, notes
        finally:
            workbook.close()
    if suffix == ".xls":
        try:
            import xlrd
        except ImportError:
            raise QAError("旧版 Excel 需要安装 documents 扩展；可暂时另存为 XLSX 或 CSV。") from None
        workbook = xlrd.open_workbook(file_contents=raw, on_demand=True)
        try:
            xls_preview: dict[str, Any] = {}
            for sheet in workbook.sheets()[:20]:
                header = [str(value) for value in sheet.row_values(0)] if sheet.nrows else []
                xls_preview[sheet.name] = {"columns": header, "rows": [
                    [safe({header[index] if index < len(header) else f"col_{index}": value}).popitem()[1] for index, value in enumerate(sheet.row_values(row))]
                    for row in range(1, min(sheet.nrows, 11))
                ]}
            notes.append("每张表只预览表头和前 10 行，最多 20 张表；第一行暂按表头处理。")
            return json.dumps(safe(xls_preview), ensure_ascii=False, indent=2, default=str), visuals, notes
        finally:
            workbook.release_resources()
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            raise QAError("本地 PDF 提取需要 documents 扩展；也可由交互端直接阅读，不能当成已读。") from None
        pdf_reader = PdfReader(BytesIO(raw))
        if pdf_reader.is_encrypted:
            try:
                unlocked = bool(pdf_reader.decrypt(""))
            except Exception:
                unlocked = False
            if not unlocked:
                raise QAError("PDF 已加密，本轮未读取。")
        if len(pdf_reader.pages) > 100:
            raise QAError("PDF 超过 100 页，请按本次需求拆分。")
        text = "\n".join(page.extract_text() or "" for page in pdf_reader.pages)
        visuals.append(str(path))
        notes.append("PDF 文字已提取，扫描页和原型图片仍需交互端核对。")
        return text, visuals, notes
    if suffix in {".md", ".txt", ".text", ".log", ".rst", ".curl", ".feature"}:
        return _decode(raw), visuals, notes
    if suffix in {".chls", ".chlz"}:
        raise QAError("Charles 原生会话文件无法直接读取；请在 Charles 中用 File → Export Session 导出 HAR 或 JSON Session。")
    raise QAError("此格式暂不能自动读取，其他资料和任务会继续。")


def _tile(source: Source, assets: Path | None) -> None:
    if assets is None:
        return
    for image in source.images:
        width, height, overview, tiles, note = tile_image(Path(image.path), assets / "tiles")
        image.width, image.height, image.overview, image.tiles = width, height, overview, tiles
        if note:
            source.notes.append(f"图片 {image.index:02d}：{note}。")
    tiled = [image for image in source.images if image.tiles]
    if tiled:
        source.notes.append(f"{len(tiled)} 张大图已切块，阅读时按切块逐张放大核对。")


def read_source(path: Path, group: str, assets: Path | None = None) -> Source:
    """Read one file; `assets` is the project-local directory for exported images."""
    started = perf_counter()
    source = Source(group=cast(Any, group), path=str(path), status="unreadable")
    try:
        require_external(path)
        stat = path.stat()
        source.size, source.modified_ns = stat.st_size, stat.st_mtime_ns
        if not path.is_file() or source.size > MAX_BYTES:
            raise QAError("文件不是普通文件或超过 40 MB，本轮未读取。")
        with path.open("rb") as file:
            raw = file.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise QAError("文件超过 40 MB，本轮未读取。")
        after = path.stat()
        if (stat.st_size, stat.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise QAError("读取过程中资料发生变化，请保存文件后重新读取。")
        source.digest = sha256(raw).hexdigest()
        if path.suffix.lower() in IMAGE_SUFFIXES:
            source.status = "native"
            source.visuals = [str(path)]
            source.images = [Visual(index=1, path=str(path), alt=path.stem)]
            source.notes = ["需要交互端使用图片阅读工具；尚未完成语义理解。"]
            _tile(source, assets)
        else:
            images: list[Visual] = []
            derived: list[str] = []
            text, visuals, notes = _extract(path, raw, assets, images, derived)
            source.images, source.derived_files = images, derived
            source.text = str(safe(text))[:MAX_TEXT]
            source.visuals, source.notes = visuals, notes
            source.status = "text" if source.text.strip() else "native" if visuals else "unreadable"
            if len(text) > MAX_TEXT:
                source.notes.append("文字预览已截断，需要按任务阅读原文件剩余内容。")
            if not source.text.strip():
                source.notes.append("没有提取到有效文字，不能据此判断资料已经理解。")
            for visual in visuals:
                asset = Path(visual)
                if asset != path and asset.stat().st_size <= MAX_BYTES:
                    source.digest = sha256((source.digest + sha256(asset.read_bytes()).hexdigest()).encode()).hexdigest()
            if images:
                source.notes.insert(0, f"包含 {len(images)} 张图片，已导出为本地文件；提交草稿前需要逐张阅读。")
                _tile(source, assets)
    except Exception as error:
        source.status = "unreadable"
        message = str(error) if isinstance(error, QAError) else "文件提取失败，请核对格式或通过交互端阅读。"
        source.notes.append(str(safe(message)))
    source.duration_ms = round((perf_counter() - started) * 1000, 3)
    return source


def _paths(root: Path, *, excluded: set[Path] | None = None) -> list[Path]:
    ignored = excluded or set()
    if root.is_file():
        return [] if root.resolve() in ignored else [root]
    if not root.is_dir():
        return []
    paths: list[Path] = []

    def onerror(error: OSError) -> None:
        raise QAError("资料目录无法完整遍历，请检查目录权限。") from None

    for directory, directories, files in os.walk(root, followlinks=False, onerror=onerror):
        directories[:] = sorted(name for name in directories if name not in IGNORED_DIRS and not name.startswith("."))
        for name in sorted(files):
            path = Path(directory) / name
            resolved = path.resolve()
            if not name.startswith(".") and resolved not in ignored and resolved.is_relative_to(root):
                paths.append(resolved)
                if len(paths) > MAX_FILES:
                    return paths
    return paths


def collect_inputs(config: QAConfig) -> tuple[list[Source], list[Question], str]:
    sources: list[Source] = []
    issues: list[Question] = []
    excluded = {config.path.resolve()}
    for group, root in config.inputs.items():
        if root is None:
            continue
        try:
            paths = _paths(root, excluded=excluded)
        except QAError as error:
            issues.append(Question(category="inputs", question=f"这组资料未能读取：{GROUP_LABELS[group]}", reason=str(error)))
            continue
        if not paths:
            issues.append(Question(category="inputs", question=f"{GROUP_LABELS[group]}路径不存在或没有可读文件：{root}"))
        if len(paths) > MAX_FILES:
            issues.append(Question(category="inputs", question=f"{GROUP_LABELS[group]}超过 {MAX_FILES} 个文件，本轮只读取前 {MAX_FILES} 个。"))
        for path in paths[:MAX_FILES]:
            source = read_source(path, group, config.project_dir / "visuals")
            sources.append(source)
            if source.status == "unreadable":
                issues.append(Question(category="inputs", question=f"这份资料未能读取：{path.name}", reason="；".join(source.notes)))
    identity = {"paths": {key: str(value) if value else None for key, value in config.inputs.items()}, "files": [
        {"group": source.group, "path": source.path, "digest": source.digest, "size": source.size,
         "status": source.status, "visuals": source.visuals, "notes": source.notes,
         "images": [image.model_dump(mode="json") for image in source.images]}
        for source in sources
    ], "issues": [issue.model_dump(mode="json") for issue in issues]}
    fingerprint = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return sources, issues, fingerprint
