"""Canonical question ratings and compatibility with historical teaching labels."""

RATINGS = ("1", "2", "3", "3.5", "4", "4.5", "5")
LEGACY_RATINGS = {
    "easy": "1", "normal": "3", "medium": "3", "easy_error": "3",
    "hard": "4.5", "challenge": "5", "qiangji": "5",
}


def canonical_rating(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    value = str(value).strip()
    value = value.removesuffix(".0")
    return LEGACY_RATINGS.get(value, value if value in RATINGS else None)


def rating_options():
    return [
        {"value": value, "label": "★" * int(float(value)) + ("☆" if "." in value else "") + f" {value}",
         "color": "text-amber-700 bg-amber-50 border-amber-200"}
        for value in RATINGS
    ]


def optional_error_prone(value):
    if value is True or value == "true":
        return True
    if value is None or value is False or value in ("", "unset", "false"):
        return None
    raise ValueError("易错题只能标记为易错或留空。")


def optional_comprehension(value):
    if value is None or value in ("", "unset"):
        return None
    if type(value) in (str, int) and str(value) in ("1", "2", "3", "4", "5"):
        return int(value)
    raise ValueError("题目理解难度必须为 1 至 5 的整数或留空。")


def normalize_import_ratings(question):
    old_rating = question.get("difficulty")
    question["difficulty"] = canonical_rating(old_rating)
    for field, validator in (
        ("is_error_prone", optional_error_prone),
        ("comprehension_difficulty", optional_comprehension),
    ):
        value = question.get(field, True if field == "is_error_prone" and old_rating == "easy_error" else None)
        try:
            question[field] = validator(value)
        except ValueError:
            question[field] = None


def apply_difficulty_filter(query, model, value, *, only_error_prone=False):
    if only_error_prone or value == "easy_error":
        query = query.filter(model.is_error_prone.is_(True))
    if value and value != "easy_error":
        query = query.filter(model.difficulty == (canonical_rating(value) or value))
    return query


def apply_rating_range_filters(query, model, *, difficulty_min=None, difficulty_max=None,
                               comprehension_difficulty_min=None, comprehension_difficulty_max=None,
                               is_error_prone=None):
    if difficulty_min not in (None, "") or difficulty_max not in (None, ""):
        lower = canonical_rating(difficulty_min) if difficulty_min not in (None, "") else RATINGS[0]
        upper = canonical_rating(difficulty_max) if difficulty_max not in (None, "") else RATINGS[-1]
        if lower is None or upper is None or RATINGS.index(lower) > RATINGS.index(upper):
            raise ValueError("综合难度区间无效，上限不能低于下限。")
        query = query.filter(model.difficulty.in_(RATINGS[RATINGS.index(lower):RATINGS.index(upper) + 1]))

    lower_level = optional_comprehension(comprehension_difficulty_min)
    upper_level = optional_comprehension(comprehension_difficulty_max)
    if lower_level is not None and upper_level is not None and lower_level > upper_level:
        raise ValueError("题目理解难度上限不能低于下限。")
    if lower_level is not None:
        query = query.filter(model.comprehension_difficulty >= lower_level)
    if upper_level is not None:
        query = query.filter(model.comprehension_difficulty <= upper_level)

    if is_error_prone is True:
        query = query.filter(model.is_error_prone.is_(True))
    elif is_error_prone is False:
        query = query.filter(model.is_error_prone.is_not(True))
    elif is_error_prone is not None:
        raise ValueError("易错题筛选必须为布尔值或留空。")
    return query


AI_RATING_RULE = (
    '综合难度 difficulty 只取字符串 1、2、3、3.5、4、4.5、5，1 最容易，5 最难。'
    '只有题目存在明确的典型易错陷阱时，is_error_prone 填 true，否则留空或填 null。'
    'comprehension_difficulty 只评估读懂题意、转化题设条件的难度，取整数 1 到 5；无法判断时留空或填 null。'
)
