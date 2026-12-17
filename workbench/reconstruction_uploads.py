from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import math
import re
import shutil
import uuid
import warnings
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_PDF_PAGES = 20
MAX_PAGE_PIXELS = 20_000_000
MAX_TOTAL_PIXELS = 120_000_000
_SAFE_ID = re.compile(r"^[a-f0-9]{32}$")
_IMAGE_TYPES = {".png": ("PNG", "image/png"), ".jpg": ("JPEG", "image/jpeg"), ".jpeg": ("JPEG", "image/jpeg"), ".webp": ("WEBP", "image/webp")}


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _image_page(image: Image.Image) -> tuple[bytes, int, int]:
    image = ImageOps.exif_transpose(image)
    width, height = image.size
    if width <= 0 or height <= 0 or width * height > MAX_PAGE_PIXELS:
        raise ValueError("图片分辨率超过安全上限。")
    image = image.convert("RGB")
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue(), width, height


def _pdf_pages(raw: bytes) -> list[tuple[bytes, int, int, list[list[float]]]]:
    try:
        import fitz
    except ImportError as exc:
        raise ValueError("当前服务缺少 PDF 分页组件，无法处理 PDF。") from exc
    try:
        document = fitz.open(stream=raw, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        raise ValueError("PDF 内容无效或无法读取。") from exc
    with document:
        if document.is_encrypted:
            raise ValueError("加密 PDF 暂不支持。")
        if not 1 <= document.page_count <= MAX_PDF_PAGES:
            raise ValueError(f"PDF 页数须为 1 至 {MAX_PDF_PAGES} 页。")
        pages: list[tuple[bytes, int, int, list[list[float]]]] = []
        total_pixels = 0
        for page in document:
            frame = page.rect
            unrotated_area = max(float(page.cropbox.width * page.cropbox.height), 1.0)
            scale = min(2.0, math.sqrt(MAX_PAGE_PIXELS / unrotated_area))
            pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            width, height = int(pixmap.width), int(pixmap.height)
            total_pixels += width * height
            if width <= 0 or height <= 0 or width * height > MAX_PAGE_PIXELS or total_pixels > MAX_TOTAL_PIXELS:
                raise ValueError("PDF 渲染后的像素总量超过安全上限。")
            image_bytes = pixmap.tobytes("png")
            rendered = Image.open(io.BytesIO(image_bytes))
            rendered.verify()
            regions: list[list[float]] = []
            for info in page.get_image_info(xrefs=True):
                bbox = fitz.Rect(info["bbox"]) * page.rotation_matrix
                sx = width / max(float(frame.width), 1.0)
                sy = height / max(float(frame.height), 1.0)
                x0 = max(0, min(width, int(round(bbox.x0 * sx))))
                y0 = max(0, min(height, int(round(bbox.y0 * sy))))
                x1 = max(0, min(width, int(round(bbox.x1 * sx))))
                y1 = max(0, min(height, int(round(bbox.y1 * sy))))
                if x1 > x0 and y1 > y0:
                    regions.append([x0, y0, x1 - x0, y1 - y0])
            pages.append((image_bytes, width, height, regions))
        return pages


def stage_visual_upload(filename: str, content_base64: str, uploads_dir: Path) -> dict[str, Any]:
    try:
        raw = base64.b64decode(str(content_base64 or ""), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("上传内容无效。") from exc
    if not raw:
        raise ValueError("上传内容为空。")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValueError("文件超过 20 MiB 上传限制。")
    suffix = Path(str(filename or "").replace("\\", "/").split("/")[-1]).suffix.lower()
    pages: list[tuple[bytes, int, int, list[list[float]]]]
    if suffix == ".pdf":
        if not raw.startswith(b"%PDF-"):
            raise ValueError("文件扩展名与实际 PDF 内容不匹配。")
        pages = _pdf_pages(raw)
    elif suffix in _IMAGE_TYPES:
        expected_format, _ = _IMAGE_TYPES[suffix]
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(raw)) as image:
                    if image.format != expected_format:
                        raise ValueError("文件扩展名与实际图片内容不匹配。")
                    image.verify()
                with Image.open(io.BytesIO(raw)) as image:
                    normalized, width, height = _image_page(image)
        except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
            raise ValueError("图片分辨率超过安全上限。") from exc
        except (OSError, SyntaxError) as exc:
            raise ValueError("图片内容无效或无法读取。") from exc
        pages = [(normalized, width, height, [])]
    else:
        raise ValueError("仅支持 PNG、JPEG、WebP 与 PDF。")

    upload_id = uuid.uuid4().hex
    root = (uploads_dir / "reconstruction" / upload_id).resolve()
    parent = (uploads_dir / "reconstruction").resolve()
    if parent not in root.parents:
        raise ValueError("上传路径无效。")
    parent.mkdir(parents=True, exist_ok=True)
    temp = parent / f".{upload_id}.tmp"
    try:
        temp.mkdir(parents=True, exist_ok=False)
        metadata = []
        for index, (body, width, height, regions) in enumerate(pages, start=1):
            name = f"page-{index:03d}.png"
            (temp / name).write_bytes(body)
            metadata.append({
                "page_no": index,
                "filename": name,
                "width_px": width,
                "height_px": height,
                "source_hash": _sha256(body),
                "asset_regions": regions,
            })
        manifest = {
            "upload_id": upload_id,
            "filename": Path(str(filename or "source")).name,
            "source_hash": _sha256(raw),
            "page_count": len(metadata),
            "pages": metadata,
        }
        (temp / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(root)
    except Exception:
        shutil.rmtree(temp, ignore_errors=True)
        raise
    return {
        "upload_id": upload_id,
        "filename": manifest["filename"],
        "page_count": len(metadata),
        "source_hash": manifest["source_hash"],
        "pages": [
            {**{key: value for key, value in page.items() if key != "filename"},
             "preview_url": f"/api/workbench/reconstruction/uploads/{upload_id}/pages/{page['page_no']}"}
            for page in metadata
        ],
    }


def load_visual_upload(upload_id: str, uploads_dir: Path) -> tuple[Path, dict[str, Any]]:
    if not _SAFE_ID.fullmatch(str(upload_id or "")):
        raise ValueError("上传记录不存在或已失效。")
    root = (uploads_dir / "reconstruction" / upload_id).resolve()
    base = (uploads_dir / "reconstruction").resolve()
    if base not in root.parents:
        raise ValueError("上传记录不存在或已失效。")
    try:
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("上传记录不存在或已失效。") from exc
    if manifest.get("upload_id") != upload_id or not isinstance(manifest.get("pages"), list):
        raise ValueError("上传记录不存在或已失效。")
    return root, manifest


def read_visual_page(upload_id: str, page_no: int, uploads_dir: Path) -> tuple[bytes, dict[str, Any]]:
    root, manifest = load_visual_upload(upload_id, uploads_dir)
    page = next((item for item in manifest["pages"] if isinstance(item, dict) and item.get("page_no") == page_no), None)
    if not isinstance(page, dict):
        raise ValueError("上传页面不存在或已失效。")
    name = str(page.get("filename") or "")
    if not re.fullmatch(r"page-\d{3}\.png", name):
        raise ValueError("上传页面记录无效。")
    path = (root / name).resolve()
    if path.parent != root:
        raise ValueError("上传页面路径无效。")
    try:
        body = path.read_bytes()
        with Image.open(io.BytesIO(body)) as image:
            image.verify()
        with Image.open(io.BytesIO(body)) as image:
            width, height = image.size
    except (OSError, SyntaxError) as exc:
        raise ValueError("上传页面内容已损坏。") from exc
    if _sha256(body) != str(page.get("source_hash") or "") or (width, height) != (page.get("width_px"), page.get("height_px")):
        raise ValueError("上传页面内容完整性校验失败。")
    return body, page
