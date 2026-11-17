"""Read local materials without executing HTML, macros, or curl commands."""

from __future__ import annotations

from collections import Counter
import csv
from hashlib import sha256
from html.parser import HTMLParser
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import re
from time import perf_counter
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree
from zipfile import ZipFile

import yaml

from bdd_framework.config.models import RedactionConfig
from bdd_framework.config.redaction import redact_data
from bdd_framework.qa.config import QAConfig, QAError, require_external
from bdd_framework.qa.captures import is_capture, render
from bdd_framework.qa.models import GROUP_LABELS, Question, Source, Visual
from bdd_framework.qa.visuals import MAX_IMAGES, decode_data_uri, export_image, tile_image, write_bytes


MAX_BYTES = 40_000_000
MAX_FILES = 200
MAX_TEXT = 20_000
REDACTION = RedactionConfig(max_text_length=4_000_000)
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff"}
IGNORED_DIRS = {".git", ".qa-agent", ".venv", "node_modules", "__pycache__"}


def safe(value: object) -> object:
    redacted = redact_data(value, config=REDACTION)

    def visit(item: object) -> object:
        if isinstance(item, dict):
            return {key: visit(child) for key, child in item.items()}
        if isinstance(item, list):
            return [visit(child) for child in item]
        if isinstance(item, str):
            return re.sub(
                r"(?i)(?<!\S)(?P<prefix>(?:--user|--cookie|-u|-b)(?:\s+|=))(?P<value>'[^']*'|\"[^\"]*\"|[^\s]+)",
                lambda match: match.group("prefix") + "'***REDACTED***'",
                item,
            )
        return item

    return visit(redacted)


VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SKIPPED_TAGS = {"script", "style", "nav", "button", "noscript", "template", "footer", "svg", "head"}
SKIPPED_CLASSES = {"sidebar", "toc", "foot", "footer", "side-head", "side-foot", "hero-meta", "fl-badge"}


class HTMLText(HTMLParser):
    """Collect visible text and images, remembering whether they sit in article/main."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[tuple[str, bool]] = []
        self.parts: list[tuple[str, str]] = []
        self.images: list[tuple[str, str, str, str]] = []

    def _skipped(self) -> bool:
        return any(skip for _, skip in self.stack)

    def _scope(self) -> str:
        tags = {tag for tag, _ in self.stack}
        return "article" if "article" in tags else "main" if "main" in tags else "body"

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "img":
            if not self._skipped() and values.get("src"):
                alt = " ".join((values.get("alt") or "").split())[:200]
                near = next((text for scope, text in reversed(self.parts) if not text.startswith("[图片 ")), "")
                self.images.append((values["src"] or "", alt, near[:80], self._scope()))
                self.parts.append((self._scope(), f"[图片 {len(self.images):02d}：{alt or '无替代文字'}]"))
            return
        if tag in VOID_TAGS:
            return
        classes = set((values.get("class") or "").split())
        skip = tag in SKIPPED_TAGS or bool(classes & SKIPPED_CLASSES) or "hidden" in values or values.get("aria-hidden") == "true"
        self.stack.append((tag, skip))

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                return

    def handle_data(self, data: str) -> None:
        if not self._skipped() and data.strip():
            self.parts.append((self._scope(), " ".join(data.split())))

    def chosen(self) -> str:
        scopes = {scope for scope, _ in self.parts} | {image[3] for image in self.images}
        return "article" if "article" in scopes else "main" if "main" in scopes else "body"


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


def _html(path: Path, raw: bytes, assets: Path | None, images: list[Visual], notes: list[str]) -> tuple[str, list[str]]:
    parser = HTMLText()
    parser.feed(_decode(raw))
    scope = parser.chosen()
    keep = (lambda item: item == "article") if scope == "article" else (lambda item: item in {"article", "main"}) if scope == "main" else (lambda item: True)
    visuals: list[str] = []
    skipped: Counter[str] = Counter()
    numbering = {}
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
            asset = (path.parent / unquote(parsed.path)).resolve()
            if not (asset.is_relative_to(path.parent) and asset.is_file() and asset.suffix.lower() in IMAGE_SUFFIXES):
                skipped["本地图片无法安全读取，需要补充图片资料"] += 1
                continue
            require_external(asset)
        images.append(Visual(index=index, path=str(asset), alt=alt, near_text=near))
        visuals.append(str(asset))
    for reason, count in skipped.items():
        notes.append(f"{count} 张图片：{reason}。")
    text = []
    for where, part in parser.parts:
        if not keep(where):
            continue
        match = re.fullmatch(r"\[图片 (\d+)：(.*)\]", part)
        text.append(f"[图片 {numbering[int(match.group(1))]:02d}：{match.group(2)}]" if match else part)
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
            return json.dumps(safe(value), ensure_ascii=False, indent=2), visuals, notes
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
            text = "\n".join(
                "".join(element.text or "" for element in paragraph.iter() if element.tag.endswith("}t"))
                for paragraph in document.iter() if paragraph.tag.endswith("}p")
            )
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
            preview = {}
            for sheet in workbook.worksheets[:20]:
                rows = list(sheet.iter_rows(max_row=11, values_only=True))
                header = [str(value) for value in rows[0]] if rows else []
                preview[sheet.title] = {"columns": header, "rows": [
                    [safe({header[index]: value}).popitem()[1] for index, value in enumerate(row)]
                    for row in rows[1:]
                ]}
            notes.append("每张表预览前 11 行，最多 20 张表；公式按文本读取，不执行公式或宏。")
            return json.dumps(safe(preview), ensure_ascii=False, indent=2, default=str), visuals, notes
        finally:
            workbook.close()
    if suffix == ".xls":
        try:
            import xlrd
        except ImportError:
            raise QAError("旧版 Excel 需要安装 documents 扩展；可暂时另存为 XLSX 或 CSV。") from None
        workbook = xlrd.open_workbook(file_contents=raw, on_demand=True)
        try:
            preview = {}
            for sheet in workbook.sheets()[:20]:
                header = [str(value) for value in sheet.row_values(0)] if sheet.nrows else []
                preview[sheet.name] = {"columns": header, "rows": [
                    [safe({header[index]: value}).popitem()[1] for index, value in enumerate(sheet.row_values(row))]
                    for row in range(1, min(sheet.nrows, 11))
                ]}
            notes.append("每张表只预览表头和前 10 行，最多 20 张表；第一行暂按表头处理。")
            return json.dumps(safe(preview), ensure_ascii=False, indent=2, default=str), visuals, notes
        finally:
            workbook.release_resources()
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            raise QAError("本地 PDF 提取需要 documents 扩展；也可由交互端直接阅读，不能当成已读。") from None
        reader = PdfReader(BytesIO(raw))
        if reader.is_encrypted:
            raise QAError("PDF 已加密，本轮未读取。")
        if len(reader.pages) > 100:
            raise QAError("PDF 超过 100 页，请按本次需求拆分。")
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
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
    source = Source(group=group, path=str(path), status="unreadable")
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


def _paths(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    if not root.is_dir():
        return []
    paths: list[Path] = []
    def onerror(error: OSError) -> None:
        raise QAError("资料目录无法完整遍历，请检查目录权限。") from None

    for directory, directories, files in os.walk(root, followlinks=False, onerror=onerror):
        directories[:] = sorted(name for name in directories if name not in IGNORED_DIRS and not name.startswith("."))
        for name in sorted(files):
            path = Path(directory) / name
            if not name.startswith(".") and path.resolve().is_relative_to(root):
                paths.append(path.resolve())
                if len(paths) > MAX_FILES:
                    return paths
    return paths


def collect_inputs(config: QAConfig) -> tuple[list[Source], list[Question], str]:
    sources: list[Source] = []
    issues: list[Question] = []
    for group, root in config.inputs.items():
        if root is None:
            continue
        try:
            paths = _paths(root)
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
