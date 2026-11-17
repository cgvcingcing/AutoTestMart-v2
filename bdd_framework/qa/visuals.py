"""Export embedded images and cut large ones into readable tiles."""

from __future__ import annotations

import base64
import binascii
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from bdd_framework.qa.config import require_external


MAX_IMAGE_BYTES = 20_000_000
MAX_IMAGES = 80
MAX_PIXELS = 100_000_000
TILE = 1400
OVERLAP = 120
TILE_THRESHOLD = 2000
OVERVIEW = 1600
SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF87a", "gif"),
    (b"GIF89a", "gif"), (b"BM", "bmp"),
)


def image_kind(raw: bytes) -> str | None:
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    return next((kind for signature, kind in SIGNATURES if raw.startswith(signature)), None)


def write_bytes(path: Path, content: bytes) -> None:
    """Content-addressed files are written once and atomically."""
    if path.exists():
        return
    require_external(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as file:
            temporary = Path(file.name)
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def decode_data_uri(uri: str) -> tuple[bytes | None, str]:
    """Return image bytes, or None with a short reason."""
    header, _, payload = uri.partition(",")
    media = header[5:].split(";")[0].lower()
    if "svg" in media:
        return None, "SVG 图片未导出（可能含脚本），需要另行提供 PNG 截图"
    if ";base64" not in header.lower():
        return None, "非 base64 编码的内嵌图片未导出"
    if len(payload) > MAX_IMAGE_BYTES * 4 // 3 + 4:
        return None, "内嵌图片超过 20 MB，未导出"
    try:
        raw = base64.b64decode("".join(payload.split()), validate=False)
    except (binascii.Error, ValueError):
        return None, "内嵌图片编码损坏，未导出"
    if image_kind(raw) is None:
        return None, "内嵌图片格式无法识别，未导出"
    return raw, ""


def export_image(raw: bytes, directory: Path) -> Path:
    digest = sha256(raw).hexdigest()[:20]
    target = directory / f"{digest}.{image_kind(raw) or 'png'}"
    write_bytes(target, raw)
    return target


def tile_image(path: Path, directory: Path) -> tuple[int, int, str, list[str], str]:
    """Return width, height, overview, tiles and a note; blank tiles are skipped."""
    try:
        from PIL import Image, ImageStat
    except ImportError:
        return 0, 0, "", [], "未安装 documents 扩展（Pillow），大图未切块，需要交互端放大阅读"
    try:
        with Image.open(path) as image:
            width, height = image.size
            if width * height > MAX_PIXELS:
                return width, height, "", [], "图片像素过大，未切块，请拆分截图"
            if max(width, height) <= TILE_THRESHOLD:
                return width, height, "", [], ""
            image.load()
            digest = sha256(path.read_bytes()).hexdigest()[:20]
            scale = OVERVIEW / max(width, height)
            overview_path = directory / f"{digest}-overview.png"
            if not overview_path.exists():
                buffer = BytesIO()
                image.convert("RGB").resize((max(1, int(width * scale)), max(1, int(height * scale)))).save(buffer, "PNG")
                write_bytes(overview_path, buffer.getvalue())
            tiles: list[str] = []
            step = TILE - OVERLAP
            for top in range(0, max(1, height - OVERLAP), step):
                for left in range(0, max(1, width - OVERLAP), step):
                    box = (left, top, min(width, left + TILE), min(height, top + TILE))
                    piece = image.crop(box).convert("RGB")
                    if max(ImageStat.Stat(piece.convert("L")).stddev) < 3:
                        continue
                    target = directory / f"{digest}-y{top:05d}-x{left:05d}.png"
                    if not target.exists():
                        buffer = BytesIO()
                        piece.save(buffer, "PNG")
                        write_bytes(target, buffer.getvalue())
                    tiles.append(str(target))
            return width, height, str(overview_path), tiles, ""
    except Exception:
        return 0, 0, "", [], "图片无法解码，未切块，需要交互端直接阅读"
