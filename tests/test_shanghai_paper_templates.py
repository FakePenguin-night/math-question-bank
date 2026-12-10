from pathlib import Path
import shutil

import pymupdf
import pytest

from mathbank.database import Question
from mathbank.export_preflight import preflight_paper_export
from mathbank.paper_helper import PRACTICE_BIRD_FILENAME, build_latex_document, compile_tex_to_pdf
from mathbank.paper_layout import SHANGHAI_SCORES, SHANGHAI_TEMPLATE


def _item(qid, kind, score):
    return {"score": score, "question": {"id": qid, "content": rf"已知 $x^2={qid}$，求 $x$。",
        "question_type": kind, "answer_markdown": "ANSWER-DO-NOT-PRINT"}}


def test_shanghai_tex_uses_template_order_and_score_breakdown():
    items = []
    for kind, scores in reversed(tuple(SHANGHAI_SCORES.items())):
        items.extend(_item(len(items) + 1, kind, score) for score in scores)
    tex = build_latex_document("上海高中数学卷", "", SHANGHAI_TEMPLATE, items)
    assert tex.index("填空题（本大题共 12 题，满分 54 分") < tex.index("单项选择题（本大题共 4 题，满分 18 分")
    assert tex.index("单项选择题（本大题共 4 题，满分 18 分") < tex.index("解答题（本大题共 5 题，满分 78 分")
    assert "满分：150 分" in tex
    assert "第 1–6 题每题 4 分" in tex and "第 15–16 题每题 5 分" in tex
    assert "% MathBank-Question-Number: 21" in tex


def test_practice_tex_has_supplied_logo_order_and_writing_space(tmp_path):
    items = [_item(12, "detailed_answer", 14), _item(5, "fill_in_blank", 4)]
    tex = build_latex_document("函数练习", "", "practice", items, include_answers=True)
    assert rf"\fancyhead[L]{{\includegraphics[height=11mm]{{{PRACTICE_BIRD_FILENAME}}}}}" in tex
    assert r"\mathbankneedspace{48mm}" in tex
    assert r"\addvspace{6cm}" in tex
    assert "ANSWER-DO-NOT-PRINT" not in tex and r"\section{" not in tex
    assert tex.index("% MathBank-Question-ID: 12") < tex.index("% MathBank-Question-ID: 5")
    image = Path(__file__).resolve().parents[1] / "static" / PRACTICE_BIRD_FILENAME
    _, assets = preflight_paper_export(items, {"practice": tex}, target="pdf",
        uploads_dir=tmp_path, directory=tmp_path, template_assets={PRACTICE_BIRD_FILENAME: image})
    assert assets == [str(image)]


@pytest.mark.skipif(shutil.which("xelatex") is None, reason="XeLaTeX is not installed")
def test_practice_pdf_header_spans_body_and_bird_keeps_first_page_position():
    items = [_item(number, "detailed_answer", 5) for number in range(1, 8)]
    tex = build_latex_document("数学作业练习", "", "practice", items)
    image = Path(__file__).resolve().parents[1] / "static" / PRACTICE_BIRD_FILENAME
    pdf, log = compile_tex_to_pdf(tex, [str(image)])
    assert pdf, log

    margin = 15 * 72 / 25.4
    with pymupdf.open(stream=pdf, filetype="pdf") as document:
        assert len(document) >= 2
        first_bird, = document[0].get_image_info()
        for page in document:
            bird, = page.get_image_info()
            assert bird["bbox"] == pytest.approx(first_bird["bbox"], abs=0.2)
            assert bird["bbox"][0] == pytest.approx(margin, abs=0.2)
            rule, = [drawing["rect"] for drawing in page.get_drawings()
                     if bird["bbox"][3] < drawing["rect"].y0 < 27 * 72 / 25.4
                     and drawing["rect"].width > page.rect.width / 2]
            assert (rule.x0, rule.x1) == pytest.approx((margin, page.rect.width - margin), abs=0.2)


def test_pdf_export_defaults_to_shanghai_and_honors_explicit_old_template(client, db_session, monkeypatch):
    import main

    choice = Question(content="选择题题干", question_type="single_choice")
    fill = Question(content="填空题题干", question_type="fill_in_blank")
    db_session.add_all([choice, fill])
    db_session.commit()
    payload = {"questions": [{"id": choice.id, "score": 4}, {"id": fill.id, "score": 4}]}
    sources = []

    def compile_pdf(tex, images):
        sources.append(tex)
        return b"%PDF", ""

    monkeypatch.setattr(main, "compile_tex_to_pdf", compile_pdf)
    monkeypatch.setattr(main, "preflight_paper_export", lambda *a, **kw: ({"id": "fixture"}, []))
    headers = {"X-Local-Token": main.LOCAL_TOKEN}
    assert client.post("/api/paper/export/pdf", json=payload, headers=headers).status_code == 200
    assert sources[0].index("填空题题干") < sources[0].index("选择题题干")
    assert "单项选择题（本大题共" in sources[0]
    assert client.post("/api/paper/export/pdf", json={**payload, "paper_type": "exam_19"}, headers=headers).status_code == 200
    assert sources[1].index("选择题题干") < sources[1].index("填空题题干")
    assert client.post("/api/paper/export/pdf", json={**payload, "paper_type": "invalid"}, headers=headers).status_code == 400
