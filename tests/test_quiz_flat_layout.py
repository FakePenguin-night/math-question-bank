"""Mixed daily practice questions retain selected order without type headings."""
from io import BytesIO

from docx import Document
import pytest

from mathbank.paper_helper import build_latex_document
from mathbank.word_export_helper import build_word_document


def mixed_items():
    return [{"score": 7, "solution_space": 0, "question": {
        "id": identity, "question_type": kind, "content": text, "answer_markdown": answer,
    }} for identity, kind, text, answer in [
        (31, "detailed_answer", "已知甲条件，请写出证明。", "甲题解析。"),
        (12, "single_choice", "乙题选择正确结论。", "乙题解析。"),
        (27, "fill_in_blank", "丙题填写结果。", "丙题解析。"),
        (18, "detailed_answer", "根据丁条件求解。", "丁题解析。"),
    ]]


def test_quiz_tex_uses_selection_order_and_only_continuous_question_numbers():
    tex = build_latex_document("日常练习", "", "quiz", mixed_items(), include_answers=True,
                               section_order=["fill_in_blank", "single_choice", "detailed_answer"])
    assert r"\section{" not in tex and "[points =" not in tex
    assert [tex.index(f"% MathBank-Question-ID: {identity}\n") for identity in (31, 12, 27, 18)] == sorted(
        tex.index(f"% MathBank-Question-ID: {identity}\n") for identity in (31, 12, 27, 18))
    for number in range(1, 5):
        assert f"% MathBank-Question-Number: {number}\n" in tex
    assert "甲题解析" in tex and "丁题解析" in tex
    assert tex.count(r"\begin{problem}") == 2
    assert tex.count(r"\begin{question}") == 2


def test_quiz_word_uses_same_numbers_for_mixed_questions_and_answers():
    raw, diagnostics = build_word_document("日常练习", "", "quiz", mixed_items(), include_answers=True,
                                           section_order=["fill_in_blank", "single_choice", "detailed_answer"])
    document = Document(BytesIO(raw))
    text = "\n".join(p.text for p in document.paragraphs)
    assert "单选题" not in text and "填空题" not in text and "解答题" not in text
    stems = ["已知甲条件", "乙题选择", "丙题填写", "根据丁条件"]
    assert [text.index(stem) for stem in stems] == sorted(text.index(stem) for stem in stems)
    for number, stem in enumerate(stems, 1):
        assert any(p.text.startswith(f"{number}. ") and stem in p.text for p in document.paragraphs)
    assert text.index("甲题解析") < text.index("乙题解析") < text.index("丙题解析") < text.index("丁题解析")
    assert not diagnostics["failed_formulas"]


def test_standard_exam_still_groups_mixed_questions_by_type():
    tex = build_latex_document("常规试卷", "", "exam", mixed_items())
    assert r"\section{" in tex
    assert tex.index("% MathBank-Question-ID: 12\n") < tex.index("% MathBank-Question-ID: 31\n")


@pytest.mark.parametrize("paper_type,has_subject", [("exam", False), ("quiz", False), ("exam_19", True)])
def test_paper_only_renders_legacy_subject_line(paper_type, has_subject):
    tex = build_latex_document("数学作业练习", "第一周", paper_type, mixed_items())
    assert (r"\subject[2.3em]{数学}" in tex) is has_subject
    assert r"\title{数学作业练习}" in tex
    assert "第一周" in tex
