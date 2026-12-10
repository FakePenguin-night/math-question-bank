"""Original answer pixels, fallback, ownership and cancellation without AI calls."""
from copy import deepcopy
import json
from types import SimpleNamespace

from PIL import Image
import pymupdf
import pytest

from mathbank import pdf_answer_screenshots as screenshots
from mathbank.ai_providers import resolve_ocr_provider
from mathbank.task_manager import TaskCancelled


@pytest.fixture
def state(tmp_path):
    root = tmp_path / "uploads"
    output = root / "tmp"
    output.mkdir(parents=True)
    urls = []
    for page, color in ((1, "red"), (2, "blue")):
        name = f"pdf_page_test_{page}.png"
        Image.new("RGB", (100, 100), color).save(output / name)
        urls.append("/static/uploads/tmp/" + name)
    stem = "1. 已知函数，求最大值。"
    first = "【解析】先求导数，计算驻点。"
    last = "代回原式，所以最大值为四。"
    texts = [stem + "\n" + first, last]
    source = "\n\n".join(texts)
    start = len(stem) + 1
    diagnostics = {"source_matches": [
        {"question_index": 0, "field": "content", "source_number": 1,
         "source_start": 0, "source_end": len(stem), "source_excerpt": stem},
        {"question_index": 0, "field": "answer_markdown", "source_number": 1,
         "source_start": start, "source_end": len(source), "source_excerpt": source[start:]},
    ]}
    questions = [{"content": stem, "answer_markdown": "识别文字不完整", "image_paths": []}]
    pages = [{"page_number": n, "origin": "joint_vision", "markdown": text, "figures": []}
             for n, text in enumerate(texts, 1)]
    regions = [{"page": 1, "bbox": [0, 200, 1000, 600], "first": "先求导数", "last": "计算驻点"},
               {"page": 2, "bbox": [0, 0, 1000, 300], "first": "代回原式", "last": "最大值为四"}]
    items = [{"id": "answer_0", "complete": True, "same_question": True, "regions": regions}]
    provider = resolve_ocr_provider("siliconflow", {"SILICONFLOW_API_KEY": "unused-test-key",
        "SILICONFLOW_OCR_MODEL": "Qwen/Qwen3-VL-8B-Instruct"})
    state = SimpleNamespace(root=root, output=output, urls=urls, questions=questions, diagnostics=diagnostics,
                            pages=pages, items=items, provider=provider, registered=[], calls=[])
    def post(provider, payload, **kwargs):
        state.calls.append(payload)
        body = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"items": state.items})}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}}
        return SimpleNamespace(status_code=200, json=lambda: body)
    state.post = post
    return state


def run(state, **kwargs):
    return screenshots.prefer_answer_screenshots(state.questions, state.diagnostics, state.pages,
        state.urls, [1, 2], output_dir=state.output, url_prefix="/static/uploads/tmp",
        register_asset=state.registered.append, uploads_dir=state.root,
        provider=state.provider, post=state.post, **kwargs)


def test_cross_page_answer_is_original_pixels_and_keeps_transcription(state):
    report = run(state)
    assert report["adopted"] == 1 and report["pending"] == 0 and report["calls"] == 1
    question = state.questions[0]
    assert question["answer_markdown"] == f"![原卷答案与解析]({state.registered[0]})"
    assert question["document_import_answer_transcription"] == "识别文字不完整"
    assert question["image_paths"] == state.registered
    with Image.open(state.output / state.registered[0].rsplit("/", 1)[1]) as image:
        assert image.size == (100, 86)
        assert image.getpixel((10, 10)) == (255, 0, 0)
        assert image.getpixel((10, 45)) == (255, 255, 255)
        assert image.getpixel((10, 70)) == (0, 0, 255)
    assert report["usage"]["total_tokens"] == 120


@pytest.mark.parametrize("change", ["missing_page", "duplicate_id", "wrong_page", "invalid_box",
                                    "incomplete", "wrong_quote", "overlap", "unknown_id"])
def test_uncertain_regions_leave_answer_and_assets_untouched(state, change):
    item = state.items[0]
    if change == "missing_page": item["regions"].pop()
    if change == "duplicate_id": state.items.append(deepcopy(item))
    if change == "wrong_page": item["regions"][0]["page"] = 3
    if change == "invalid_box": item["regions"][0]["bbox"][0] = -1
    if change == "incomplete": item["complete"] = False
    if change == "wrong_quote": item["regions"][0]["first"] = "不属于原文的证据"
    if change == "overlap": item["regions"].insert(0, deepcopy(item["regions"][0]))
    if change == "unknown_id": item["id"] = "another_question"
    original = deepcopy(state.questions)
    report = run(state)
    assert report["adopted"] == 0 and len(state.calls) == 1
    assert state.questions == original and not state.registered
    assert not list(state.output.glob("pdf_answer_*"))


@pytest.mark.parametrize("change", ["range", "number", "missing_answer", "edited", "duplicate_owner"])
def test_no_paid_request_without_unique_source_binding(state, change):
    if change == "range": state.diagnostics["source_matches"][1]["source_start"] += 1
    if change == "number": state.diagnostics["source_matches"][1]["source_number"] = 9
    if change == "missing_answer": state.diagnostics["source_matches"].pop()
    if change == "edited": state.questions[0]["document_import_source_edited"] = True
    if change == "duplicate_owner":
        state.diagnostics["source_matches"].append(deepcopy(state.diagnostics["source_matches"][1]))
    assert run(state)["adopted"] == 0
    assert not state.calls


def test_late_result_cannot_replace_edited_answer(state):
    post = state.post
    def edit(*args, **kwargs):
        state.questions[0]["answer_markdown"] = "手动改过的解析"
        return post(*args, **kwargs)
    state.post = edit
    assert run(state)["adopted"] == 0
    assert state.questions[0]["answer_markdown"] == "手动改过的解析"
    assert not state.registered


def test_registration_failure_keeps_answer_and_removes_new_file(state):
    def fail(url): raise OSError("test")
    state.registered = SimpleNamespace(append=fail)
    assert run(state)["adopted"] == 0
    assert state.questions[0]["answer_markdown"] == "识别文字不完整"
    assert not list(state.output.glob("pdf_answer_*"))


def test_cancellation_stops_before_model_and_keeps_answers(state):
    def cancel(): raise TaskCancelled("test")
    with pytest.raises(TaskCancelled):
        run(state, check_cancelled=cancel)
    assert not state.calls and not state.registered


def test_oversized_composite_falls_back_without_replacing_answer(state, monkeypatch):
    monkeypatch.setattr(screenshots, "LIMITS", SimpleNamespace(image_pixels=10000, image_upload_bytes=1))
    assert run(state)["adopted"] == 0
    assert not state.registered
    assert state.questions[0]["answer_markdown"] == "识别文字不完整"


def test_answer_only_diagrams_do_not_become_stem_attachments(state):
    shared, answer_only = "/static/uploads/tmp/shared.png", "/static/uploads/tmp/answer.png"
    state.questions[0].update(content=f"题干 ![图]({shared})", answer_markdown=f"![图]({shared})\n![图]({answer_only})",
                              image_paths=[shared, answer_only])
    assert run(state)["adopted"] == 1
    assert shared in state.questions[0]["image_paths"]
    assert answer_only not in state.questions[0]["image_paths"]


def test_screenshot_only_keeps_confirmed_crops_and_separates_pending_text(state):
    assert run(state)["adopted"] == 1
    answer_only = "/static/uploads/tmp/answer.png"
    pending = {"answer_markdown": f"原文 ![图]({answer_only})", "image_paths": [answer_only]}
    missing = {"content": "只有题干"}
    questions = [*state.questions, pending, missing]
    screenshots.keep_only_answer_screenshots(questions)
    screenshots.keep_only_answer_screenshots(questions)

    assert state.registered[0] in questions[0]["answer_markdown"]
    assert "document_import_answer_screenshot_pending" not in questions[0]
    assert pending["answer_markdown"] == "" and pending["image_paths"] == []
    assert pending["document_import_answer_screenshot_pending"] is True
    assert answer_only in pending["document_import_answer_transcription"]
    assert missing["document_import_answer_screenshot_pending"] is True
    assert "document_import_answer_transcription" not in missing


@pytest.mark.parametrize("page_numbers, duplicated, unshaded_tail, expected", [
    ([1, 2], False, False, 2),
    ([1], False, False, 0),  # The first answer crosses into an unselected page.
    ([1, 2], True, False, 1),  # The duplicated stem cannot own either copy.
    ([1, 2], False, True, 1),  # Decline a crop that would omit an unshaded line.
])
def test_native_shaded_answers_require_complete_pages_and_unique_stems(
    state, page_numbers, duplicated, unshaded_tail, expected,
):
    first = "已知函数根据条件求值"
    second = "若圆锥侧面积已知求角"

    def text(page, y, value):
        page.insert_text((23, y), value, fontname="china-s", fontsize=12)

    def shade(page, y0, y1):
        page.draw_rect(pymupdf.Rect(22, y0, 378, y1), color=None, fill=(.95, .95, .95))

    with pymupdf.open() as document:
        page = document.new_page(width=400, height=500)
        shade(page, 75, 120)
        shade(page, 120, 450)
        text(page, 50, "1．" + first)
        text(page, 95, "【答案】三")
        text(page, 130, "【详解】代入即可")
        page = document.new_page(width=400, height=500)
        shade(page, 24, 94)
        shade(page, 148, 208)
        text(page, 47, "故符合题意")
        if unshaded_tail:
            text(page, 111, "另有一行推导")
        text(page, 132, "2．" + second)
        text(page, 167, "【答案】四")
        text(page, 192, "【详解】由角度关系可得")
        pdf_bytes = document.tobytes()
        for page, url in zip(document, state.urls):
            page.get_pixmap().save(state.output / url.rsplit("/", 1)[1])
    questions = [{"content": first}, {"content": second}]
    if duplicated:
        questions.append({"content": first})
    report = screenshots.prefer_answer_screenshots(
        questions, {}, [], state.urls[:len(page_numbers)], page_numbers,
        output_dir=state.output, url_prefix="/static/uploads/tmp",
        register_asset=state.registered.append, uploads_dir=state.root, pdf_bytes=pdf_bytes, post=state.post,
    )
    assert report["native_adopted"] == expected
    assert not state.calls
    if expected == 2:
        first_shot = questions[0]["document_import_answer_screenshot"]
        assert first_shot["pages"] == [1, 2]
        assert first_shot["method"] == "native_shading"


def test_only_confirmed_answer_figures_are_removed_from_the_stem():
    answer = "/static/uploads/tmp/answer.png"
    stem = "/static/uploads/tmp/stem.png"
    paths = screenshots._answer_figure_paths([{"page": 2, "bbox": [58, 80, 942, 600]}], {2: [
        {"bbox": [57.9, 400, 270, 575], "image_path": answer},
        {"bbox": [58, 640, 300, 820], "image_path": stem},
    ]})
    original = f"题干\n\n![插图]({answer})\n![插图]({stem})"
    questions = [{"content": original, "image_paths": [answer, stem]},
                 {"content": original, "document_import_source_edited": True},
                 {"content": f"引用示例\n```\n![插图]({answer})\n```"}]
    assert screenshots._remove_answer_figures_from_stems(questions, paths) == 1
    assert questions[0]["content"] == f"题干\n\n![插图]({stem})"
    assert questions[0]["image_paths"] == [stem]
    assert questions[1]["content"] == original and answer in questions[2]["content"]


def test_stem_leaf_values_are_rebuilt_from_the_ruled_native_cells():
    with pymupdf.open() as document:
        page = document.new_page(width=400, height=500)
        for x in (30, 100, 130, 220):
            page.draw_line((x, 70), (x, 160))
        for y in (70, 100, 130, 160):
            page.draw_line((30, y), (220, y))
        for x, y, text in [(40, 90, "甲"), (150, 90, "乙"),
                           (40, 120, "9"), (110, 120, "0"), (150, 120, "8"),
                           (40, 150, "x 6"), (110, 150, "1"), (150, 150, "7 8")]:
            page.insert_text((x, y), text, fontname="china-s", fontsize=12)
        card = {"content": "茎叶图如下。\n\\begin{tabular}{ccc}\n & 0 & 8 \\\\\n\\end{tabular}\n求平均数。"}
        assert screenshots._restore_native_stem_leaf_table(card, document, (1, 50, 1, 180))
        assert "$9$ & $0$ & $8$" in card["content"]
        assert card["content"].endswith("求平均数。")
