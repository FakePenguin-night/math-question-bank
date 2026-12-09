"""Adapt ordered raster pages to the existing PDF import workflow."""

from pathlib import PureWindowsPath

import pymupdf

from mathbank.asset_security import (
    MAX_PDF_BYTES,
    MAX_SINGLE_IMAGE_BYTES,
    InvalidImageError,
    UploadTooLargeError,
    normalize_raster_image,
    read_stream_limited,
)
from mathbank.processing_limits import LIMITS


_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG"}
MAX_IMAGE_PAPER_PAGES = min(20, LIMITS.pdf_pages)
MAX_IMAGE_PAPER_BYTES = 50 * 1024 * 1024


def build_image_paper(files) -> tuple[bytes, str]:
    if not 1 <= len(files) <= MAX_IMAGE_PAPER_PAGES:
        raise ValueError(f"请选择 1 至 {MAX_IMAGE_PAPER_PAGES} 张试卷图片。")

    total_bytes = 0
    with pymupdf.open() as document:
        for number, upload in enumerate(files, 1):
            name = PureWindowsPath(upload.filename or "").name
            suffix = PureWindowsPath(name).suffix.lower()
            label = f"第 {number} 张图片（{name[:120]}）" if name else f"第 {number} 张图片"
            if suffix not in _FORMATS:
                raise ValueError(f"{label}仅支持 JPG、JPEG 或 PNG。")

            try:
                raw = read_stream_limited(upload.file, MAX_SINGLE_IMAGE_BYTES)
            except UploadTooLargeError as exc:
                raise UploadTooLargeError(
                    f"{label}超过 {MAX_SINGLE_IMAGE_BYTES // (1024 * 1024)} MB。"
                ) from exc
            total_bytes += len(raw)
            if total_bytes > MAX_IMAGE_PAPER_BYTES:
                raise UploadTooLargeError(f"加入{label}后，图片总大小超过 50 MB。")
            try:
                image = normalize_raster_image(
                    raw, expected_format=_FORMATS[suffix], white_background=True,
                )
            except InvalidImageError as exc:
                raise ValueError(f"{label}无法导入。{exc}") from exc

            # Match the existing 150 DPI page renderer without exceeding PDF page dimensions.
            scale = min(72 / 150, 14400 / max(image.width, image.height))
            page = document.new_page(width=image.width * scale, height=image.height * scale)
            page.insert_image(page.rect, stream=image.data)

        # A stable container lets the existing request ID replay compare the document hash.
        content = document.tobytes(deflate=True, no_new_id=True)
    if len(content) > MAX_PDF_BYTES:
        raise UploadTooLargeError(
            f"图片试卷转换后超过 {MAX_PDF_BYTES // (1024 * 1024)} MB，请减少图片页数后重试。"
        )
    stem = PureWindowsPath(files[0].filename or "").stem.strip()[:120]
    return content, f"{stem or '图片试卷'}.pdf"
