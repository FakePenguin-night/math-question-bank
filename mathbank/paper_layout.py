"""Small shared layout limits for paper previews and editable exports."""
import math
import json

SHANGHAI_TEMPLATE = "exam_shanghai"
SHANGHAI_SCORES = {
    "fill_in_blank": (4,) * 6 + (5,) * 6,
    "single_choice": (4, 4, 5, 5),
    "detailed_answer": (14, 14, 14, 18, 18),
}
SHANGHAI_COUNTS = {kind: len(scores) for kind, scores in SHANGHAI_SCORES.items()}
SHANGHAI_QUESTION_COUNT = sum(SHANGHAI_COUNTS.values())


def paper_figure_alignment(question: dict, paper_type: str) -> str:
    default = "bottom_right" if paper_type in {SHANGHAI_TEMPLATE, "exam", "quiz"} else "right"
    custom = question.get("custom_figure_align")
    if custom in ("right", "bottom_left", "center", "bottom_right"):
        return custom
    alignment = question.get("figure_align")
    if alignment and (alignment != "right" or question.get("figure_align_custom") or custom):
        return alignment
    return default


def shanghai_section_details(kind, scores, start):
    label, instruction = {
        "fill_in_blank": ("填空题", "请在答题纸相应编号的空格内填写结果。"),
        "single_choice": ("单项选择题", "每题只有一个正确选项。"),
        "detailed_answer": ("解答题", "请写出必要的文字说明、证明过程或演算步骤。"),
    }.get(kind, ("", ""))
    groups = []
    if kind in ("fill_in_blank", "single_choice"):
        from itertools import groupby
        for score, span in groupby(scores):
            end = start + sum(1 for _ in span) - 1
            numbers = str(start) if start == end else f"{start}–{end}"
            groups.append(f"第 {numbers} 题每题 {score} 分")
            start = end + 1
    breakdown = ("。其中" + "，".join(groups)) if groups else ""
    return label, f"（本大题共 {len(scores)} 题，满分 {sum(scores)} 分{breakdown}）{instruction}"

MAX_SOLUTION_SPACE_CM = 30.0
SOLUTION_LINE_PX = 21.84
SOLUTION_LINE_BP = SOLUTION_LINE_PX * 72 / 96
SOLUTION_LINE_CM = SOLUTION_LINE_PX * 2.54 / 96
MAX_SOLUTION_LINES = int(MAX_SOLUTION_SPACE_CM / SOLUTION_LINE_CM)

# (font size, nominal leading) in PDF points, before the ctex line spread.
PAPER_LINE_SPREAD = 1.3
PAPER_TYPOGRAPHY_BP = {
    "title": (18, 24),
    "subject": (14, 19),
    "subtitle": (10.5, 16),
    "section": (11, 16),
    "body": (10.5, SOLUTION_LINE_BP),
}


def paper_typography_css() -> str:
    properties = []
    for role, (size, leading) in PAPER_TYPOGRAPHY_BP.items():
        properties.append(f"--paper-{role}-size:{size * 96 / 72:.4f}px")
        # Body paragraphs use ctex's effective baseline distance. Heading
        # rows have their own margins in the browser.
        effective_leading = leading * PAPER_LINE_SPREAD if role == "body" else leading
        properties.append(f"--paper-{role}-leading:{effective_leading * 96 / 72:.4f}px")
    return ".a4-paper-sheet{" + ";".join(properties) + "}"


def paper_layout_head() -> str:
    return (
        f"<script>window.__paperSolutionLines = {{px: {SOLUTION_LINE_PX}, max: {MAX_SOLUTION_LINES}}};"
        f"window.__shanghaiPaperScores = {json.dumps(SHANGHAI_SCORES)};</script>\n"
        f"<style>{paper_typography_css()}</style>"
    )


def solution_space_line_count(item: dict) -> int | None:
    value = item.get("solution_space_lines")
    if value is None:
        return None
    if type(value) is not int or not 0 <= value <= MAX_SOLUTION_LINES:
        raise ValueError(f"本题留白须为 0–{MAX_SOLUTION_LINES} 的整数行数。")
    return value


def paper_question_overrides(item: dict) -> dict:
    """Extract validated, optional changes that belong to one paper only."""
    overrides = {}
    lines = solution_space_line_count(item)
    if lines is not None:
        overrides["solution_space_lines"] = lines
    elif item.get("solution_space") is not None:
        overrides["solution_space"] = normalize_solution_space_cm(item["solution_space"])
    return overrides


def normalize_solution_space_cm(value, default=0.0) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        result = default
    if not math.isfinite(result):
        result = default
    return round(max(0.0, min(MAX_SOLUTION_SPACE_CM, result)), 1)


OBJECTIVE_SPACE_KEYS = {
    "single_choice": "choice",
    "multi_choice": "choice",
    "fill_in_blank": "fill_in_blank",
}


def normalize_objective_solution_spaces(value) -> dict[str, float]:
    if not isinstance(value, dict):
        value = {}
    return {key: normalize_solution_space_cm(value.get(key)) for key in ("choice", "fill_in_blank")}


def item_solution_space_cm(item, question) -> float:
    lines = solution_space_line_count(item)
    if lines is not None:
        return lines * SOLUTION_LINE_CM
    value = item.get("solution_space")
    if value is None or value == "":
        value = question.get("solution_space", 0)
    return normalize_solution_space_cm(value)
