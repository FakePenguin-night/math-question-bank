"""Download and inspect actual answer PDFs through the browser export actions."""

from base64 import b64decode
import json
from io import BytesIO
import re
import shutil

from PIL import Image, ImageDraw
from docx import Document
import pymupdf
import pytest

from test_preview_browser import browser, pytestmark  # noqa: F401


ANSWERS = """button[onclick="exportPaperPdf('answers')"]"""
PAPER = """button[onclick="exportPaperPdf('paper')"]"""
WORD_PAPER = """button[onclick="exportPaperWord()"]"""
WORD_ANSWERS = """button[onclick="exportPaperWord(true)"]"""
NATIVE = pytest.mark.skipif(shutil.which("xelatex") is None, reason="XeLaTeX is not installed")


def _add_questions(browser, rows, *, paper_type="quiz", section_order=()):
    payload = json.dumps([rows, paper_type, section_order], ensure_ascii=False)
    browser.evaluate(r"""(async () => {
        const [rows, paperType, sectionOrder] = FIXTURE;
        const cart = [];
        for (const row of rows) {
            const form = new FormData();
            Object.entries({difficulty: 'normal', ...row}).forEach(([key, value]) => form.set(key, value));
            const response = await fetch('/api/questions', {method: 'POST', body: form});
            const data = await response.json();
            if (!response.ok) throw Error(JSON.stringify(data));
            cart.push({id: data.question.id, score: 5, solution_space: 0});
        }
        PaperStore.meta = {...PaperStore.meta, title: '数学专题练习', subtitle: '',
            paper_type: paperType, section_order: sectionOrder, show_notice: false, show_secret: false};
        PaperStore.cart = cart;
        PaperStore.questionsMap = {};
        await renderPaperWorkspace();
        setPaperMobilePane('preview');
        window.__printCalls = 0;
        window.print = () => { window.__printCalls++; };
        return true;
    })()""".replace("FIXTURE", payload))


def _click_action(browser, button):
    browser.command("scrollintoview", button)
    browser.settle()
    browser.command("click", button)


def _download_export(browser, button, path):
    browser.evaluate(r"""(() => {
        window.__answerDownload = null;
        const click = HTMLAnchorElement.prototype.click;
        HTMLAnchorElement.prototype.click = function () {
            if (!/\.(pdf|docx)$/.test(this.download) || !this.href.startsWith('blob:')) {
                return click.call(this);
            }
            const name = this.download;
            fetch(this.href).then(response => response.blob()).then(blob => {
                const reader = new FileReader();
                reader.onload = () => { window.__answerDownload = {name, data: reader.result.split(',')[1]}; };
                reader.readAsDataURL(blob);
            });
        };
        window.__restoreAnswerClick = () => { HTMLAnchorElement.prototype.click = click; };
        return true;
    })()""")
    try:
        _click_action(browser, button)
        browser.command("wait", "--fn", "Boolean(window.__answerDownload)")
        result = browser.evaluate("window.__answerDownload")
    finally:
        browser.evaluate("window.__restoreAnswerClick(); true")
    assert result["name"].startswith("数学专题练习")
    assert result["name"].endswith(path.suffix)
    path.write_bytes(b64decode(result["data"]))


def _sample_figure(path):
    diagram = Image.new("RGB", (420, 170), "white")
    draw = ImageDraw.Draw(diagram)
    draw.polygon([(38, 149), (377, 149), (164, 18)], outline="#172554", width=4)
    draw.line([(164, 18), (164, 149)], fill="#1d4ed8", width=3)
    diagram.save(path)


@pytest.mark.parametrize("width", [1600, 390])
def test_quiz_written_question_number_shares_first_stem_line(browser, width):
    browser.command("set", "viewport", str(width), "900")
    _add_questions(browser, [{
        "question_type": "detailed_answer",
        "content": (r"如果函数 $y=f(x)$ 与 $y=g(x)$ 满足 $f(g(x))=g(f(x))$，就称这两个函数可以交换。"
                    "\n\n(1) 判断给定的两个函数是否可以交换。\n\n(2) 说明理由。"),
    }])
    assert browser.evaluate(r"""(() => {
        const card = document.querySelector('#a4PaperPreviewSheet .paper-q-item');
        const number = card.querySelector('.paper-question-number');
        const firstText = number.nextSibling;
        if (number.textContent !== '1.' || firstText?.nodeType !== Node.TEXT_NODE
            || !firstText.data.trimStart().startsWith('如果函数') || card.querySelector('.paper-written-heading')) return false;
        const range = document.createRange();
        const start = firstText.data.indexOf('如果函数');
        range.setStart(firstText, start);
        range.setEnd(firstText, start + 4);
        const text = range.getBoundingClientRect();
        const label = number.getBoundingClientRect();
        const center = (text.top + text.bottom) / 2;
        return center >= label.top && center <= label.bottom && text.left >= label.right - 1
            && card.textContent.includes('判断给定的两个函数是否可以交换')
            && card.textContent.includes('说明理由');
    })()""")



@NATIVE
@pytest.mark.parametrize("width,paper_type,button,expected", [
    (1600, "quiz", ANSWERS, [(1, "甲"), (2, "乙"), (3, "丙")]),
    (375, "exam_19", ANSWERS, [(1, "乙"), (12, "丙"), (15, "甲")]),
    (1600, "exam", ANSWERS, [(1, "丙"), (2, "甲"), (3, "乙")]),
])
def test_downloaded_answers_include_each_stem_and_its_solution(browser, tmp_path, width, paper_type, button, expected):
    browser.command("set", "viewport", str(width), "900")
    uploads = browser.root / "static" / "uploads"
    stem = f"stem-{tmp_path.name}.png"
    answer = f"answer-{tmp_path.name}.png"
    legacy = f"legacy-{tmp_path.name}.png"
    _sample_figure(uploads / stem)
    Image.new("RGB", (220, 640), "#172554").save(uploads / answer)
    Image.new("RGB", (120, 120), "#1d4ed8").save(uploads / legacy)
    long_answer = "\n\n".join([
        r"甲题解析。由 $a_n=\frac{n(n+1)}2$ 可得：",
        f"![甲题解析图](/static/uploads/{answer})",
        *(f"推导步骤{i:03}，由递推关系计算下一项并记录该步结果。" for i in range(1, 65)),
        "甲题推导完毕。",
    ])
    _add_questions(browser, [
        {"question_type": "detailed_answer", "content": f"甲题题干。\n\n![甲题图](/static/uploads/{stem})",
         "answer_markdown": long_answer, "review": "教师评析专用文字"},
        {"question_type": "single_choice", "content": "乙题题干。", "answer_markdown": "乙题解析。",
         "image_paths": json.dumps([f"/static/uploads/{legacy}"])},
        {"question_type": "fill_in_blank", "content": "丙题题干。"},
    ], paper_type=paper_type, section_order=["fill_in_blank", "detailed_answer", "single_choice"])
    browser.evaluate("window.open = () => {throw new Error('An answer download must not open a preview tab');}; true")
    pdf_path = tmp_path / "answers.pdf"
    _download_export(browser, button, pdf_path)
    assert browser.evaluate("window.__printCalls === 0 && !document.getElementById('paperPrintOutput')")

    with pymupdf.open(pdf_path) as pdf:
        assert len(pdf) >= 2
        assert all(page.rect.width == pytest.approx(595.28, abs=1) for page in pdf)
        assert all(page.rect.height == pytest.approx(841.89, abs=1) for page in pdf)
        page_text = ["".join(page.get_text(sort=True).split()) for page in pdf]
        text = "".join(page_text)
        assert "答案与解析" in text
        assert "教师评析专用文字" not in text
        offsets = []
        for number, label in expected:
            marker = re.search(rf"(?<!\d){number}\.(?:（\d+分）)?{label}题题干", text)
            assert marker, f"Missing question {number} ({label})"
            offsets.extend([marker.start(), text.index(f"{label}题解析" if label != "丙" else "暂无答案与解析")])
        assert offsets == sorted(offsets)
        assert all(text.count(f"推导步骤{i:03}") == 1 for i in range(1, 65))
        assert sum("推导步骤" in value for value in page_text) > 1
        images = [image for page in pdf for image in page.get_image_info()]
        assert (420, 170) in [(image["width"], image["height"]) for image in images]
        assert (220, 640) in [(image["width"], image["height"]) for image in images]
        assert (120, 120) in [(image["width"], image["height"]) for image in images]


@NATIVE
def test_answer_export_reports_missing_image_and_can_retry(browser, tmp_path):
    image = browser.root / "static" / "uploads" / "missing-answer-export.png"
    _sample_figure(image)
    _add_questions(browser, [{"content": "需要核对解析配图的题目", "question_type": "detailed_answer",
                             "answer_markdown": f"解析。\n\n![](/static/uploads/{image.name})"}])
    image.unlink()
    _click_action(browser, ANSWERS)
    browser.command("wait", "--text", "预检报告")
    assert browser.evaluate("window.__printCalls === 0 && !document.getElementById('paperPrintOutput')")
    _sample_figure(image)
    _download_export(browser, ANSWERS, tmp_path / "retried.pdf")
    with pymupdf.open(tmp_path / "retried.pdf") as pdf:
        assert sum(len(page.get_image_info()) for page in pdf) == 1


@NATIVE
@pytest.mark.parametrize("paper_type,expected", [("exam", ("乙", "甲")), ("quiz", ("甲", "乙"))])
def test_toolbar_downloads_student_pdf_and_separate_word_files(browser, tmp_path, paper_type, expected):
    browser.command("set", "viewport", "375", "900")
    uploads = browser.root / "static" / "uploads"
    stem = f"docx-stem-{paper_type}.png"
    answer = f"docx-answer-{paper_type}.png"
    _sample_figure(uploads / stem)
    Image.new("RGB", (240, 450), "#172554").save(uploads / answer)
    _add_questions(browser, [
        {"question_type": "detailed_answer", "content": f"甲题正文。\n\n![题图](/static/uploads/{stem})",
         "answer_markdown": f"甲题解析。\n\n![解析图](/static/uploads/{answer})"},
        {"question_type": "fill_in_blank", "content": f"乙题正文。{paper_type}", "answer_markdown": "乙题解析。"},
    ], paper_type=paper_type)
    assert browser.evaluate("[...document.querySelectorAll('.paper-export-actions button')].map(button => button.innerText.trim())") == [
        "试卷 PDF 下载", "解析 PDF 下载", "试卷 Word 下载", "解析 Word 下载",
    ]

    pdf_path = tmp_path / "paper.pdf"
    _download_export(browser, PAPER, pdf_path)
    with pymupdf.open(pdf_path) as document:
        paper_pdf_text = "".join(page.get_text() for page in document)
        assert all(f"{label}题正文" in paper_pdf_text for label in expected)
        assert "甲题解析" not in paper_pdf_text and "乙题解析" not in paper_pdf_text
        assert sum(len(page.get_image_info()) for page in document) == 1

    for button, has_answers in [(WORD_PAPER, False), (WORD_ANSWERS, True)]:
        word_path = tmp_path / ("answers.docx" if has_answers else "paper.docx")
        _download_export(browser, button, word_path)
        document = Document(BytesIO(word_path.read_bytes()))
        word_text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        tokens = [token for number, label in enumerate(expected, 1)
                  for token in ([f"{number}. {label}题正文", f"{label}题解析"] if has_answers
                                else [f"{number}. {label}题正文"])]
        offsets = [word_text.index(token) for token in tokens]
        assert offsets == sorted(offsets)
        assert len(document.inline_shapes) == (2 if has_answers else 1)
        if not has_answers:
            assert "甲题解析" not in word_text and "乙题解析" not in word_text
