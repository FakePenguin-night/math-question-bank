import io
from types import SimpleNamespace

import pymupdf
import pytest
from PIL import Image

from mathbank import image_paper
from mathbank.asset_security import UploadTooLargeError


def page_image(name, image_format, size, color, *, transparent=False, orientation=None):
    with Image.new("RGBA" if transparent else "RGB", size, color) as image:
        output = io.BytesIO()
        if orientation:
            exif = image.getexif()
            exif[274] = orientation
            image.save(output, format=image_format, exif=exif)
        else:
            image.save(output, format=image_format)
    return SimpleNamespace(filename=name, file=io.BytesIO(output.getvalue()))


def test_image_paper_preserves_order_orientation_and_white_background():
    files = [
        page_image("题干.JPG", "JPEG", (80, 120), (20, 90, 160), orientation=6),
        page_image("第二页.jpeg", "JPEG", (100, 100), (180, 90, 20)),
        page_image("粘贴.png", "PNG", (60, 120), (255, 0, 0, 0), transparent=True),
    ]
    content, name = image_paper.build_image_paper(files)
    assert name == "题干.pdf"
    with pymupdf.open(stream=content, filetype="pdf") as document:
        assert len(document) == 3
        assert [page.rect.width / page.rect.height for page in document] == pytest.approx([1.5, 1, .5])
        colors = [page.get_pixmap(dpi=150).pixel(20, 20) for page in document]
        assert colors[0] == pytest.approx((20, 90, 160), abs=3)
        assert colors[1] == pytest.approx((180, 90, 20), abs=3)
        assert colors[2] == (255, 255, 255)
        assert all(not page.get_text() for page in document)
    for upload in files:
        upload.file.seek(0)
    assert image_paper.build_image_paper(files) == (content, name)


@pytest.mark.parametrize("filename,raw_format,message", [
    ("缩略图.png", "JPEG", "扩展名不符"),
    ("损坏.jpg", None, "无法导入"),
    ("附件.gif", "GIF", "仅支持"),
])
def test_image_paper_rejects_invalid_page(filename, raw_format, message):
    good = page_image("第一页.png", "PNG", (30, 30), "white")
    bad = (page_image(filename, raw_format, (30, 30), "white") if raw_format
           else SimpleNamespace(filename=filename, file=io.BytesIO(b"corrupt image")))
    with pytest.raises(ValueError, match=rf"第 2 张图片.*{message}"):
        image_paper.build_image_paper([good, bad])


def test_image_paper_bounds_upload_and_generated_document(monkeypatch):
    with pytest.raises(ValueError, match="请选择"):
        image_paper.build_image_paper([None] * (image_paper.MAX_IMAGE_PAPER_PAGES + 1))
    for limit, message in [
        ("MAX_SINGLE_IMAGE_BYTES", "第 1 张图片.*超过"),
        ("MAX_IMAGE_PAPER_BYTES", "图片总大小超过"),
        ("MAX_PDF_BYTES", "转换后超过"),
    ]:
        page = page_image("第一页.png", "PNG", (30, 30), "white")
        with monkeypatch.context() as change:
            change.setattr(image_paper, limit, 1)
            with pytest.raises(UploadTooLargeError, match=message):
                image_paper.build_image_paper([page])
