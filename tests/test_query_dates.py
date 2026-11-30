"""query_dates 离线测试：把用户原句里的相对日期解析成绝对日期锚点。

不调用 LLM，纯代码断言。今天固定为 2026-11-26 星期四（与 env 一致）。
核心口径：
- 下周一 → 11-30（具体那一天，kind=date）
- 这周三 → 11-25（本周三，已过去但仍是用户指定的那一天）
- 周四（裸）→ 只约束星期（kind=weekday），默认本周四 = 今天 11-26
- matter 抽取要落到事项关键词（交作业 / 考试 / 杭州出差）
"""
from datetime import date

from app.graph.nodes.query_dates import (
    DateAnchor,
    format_query_anchors,
    resolve_query_anchors,
)

TODAY = date(2026, 11, 26)  # 星期四

FULL_QUERY = (
    "这周三下午交作业，晚上社团会，周四早八考试，"
    "另外下周一要去杭州出差，帮我排一下并准备行李"
)


def _by_expr(anchors, expr):
    return next((a for a in anchors if a.expr == expr), None)


# ---------- 具体日期锚点：下周一 / 这周三 ----------
def test_next_monday_resolves_to_1130_as_date():
    anchors = resolve_query_anchors(FULL_QUERY, TODAY)
    a = _by_expr(anchors, "下周一")
    assert a is not None
    assert a.kind == "date"
    assert a.date == date(2026, 11, 30)
    assert a.weekday_idx == 0  # 星期一
    assert a.matter == "杭州出差"


def test_this_wednesday_resolves_to_1125_as_date():
    anchors = resolve_query_anchors(FULL_QUERY, TODAY)
    a = _by_expr(anchors, "这周三")
    assert a is not None
    assert a.kind == "date"
    assert a.date == date(2026, 11, 25)  # 本周三，已过去
    assert a.weekday_idx == 2
    assert a.matter == "交作业"


# ---------- 裸周X：只约束星期，不锁死具体哪一天 ----------
def test_bare_thursday_is_weekday_kind_defaulting_today():
    anchors = resolve_query_anchors(FULL_QUERY, TODAY)
    a = _by_expr(anchors, "周四")
    assert a is not None
    assert a.kind == "weekday"
    assert a.weekday_idx == 3
    assert a.date == date(2026, 11, 26)  # 本周四 = 今天，可顺延到下周同等星期
    assert a.matter == "考试"


# ---------- 相对词：明天 / 后天 ----------
def test_tomorrow_and_day_after_resolve_relative_to_today():
    anchors = resolve_query_anchors("明天交作业，后天考试", TODAY)
    by_expr = {a.expr: a for a in anchors}
    assert by_expr["明天"].date == date(2026, 11, 27)
    assert by_expr["明天"].kind == "date"
    assert by_expr["后天"].date == date(2026, 11, 28)


# ---------- MM-DD：当年，跨年回退 ----------
def test_mmdd_resolves_current_year():
    anchors = resolve_query_anchors("12-02 开会", TODAY)
    assert anchors[0].date == date(2026, 12, 2)
    assert anchors[0].kind == "date"


# ---------- 去重叠：下周三 不应同时被 周三 裸匹配吞掉 ----------
def test_overlapping_match_keeps_longer_one():
    anchors = resolve_query_anchors("下周三去北京", TODAY)
    assert len(anchors) == 1
    assert anchors[0].expr == "下周三"
    assert anchors[0].date == date(2026, 12, 2)  # 下周三


# ---------- 注入块格式 ----------
def test_format_query_anchors_renders_table_and_empty_for_no_anchors():
    block = format_query_anchors(resolve_query_anchors(FULL_QUERY, TODAY))
    assert "本句日期解析" in block
    assert "11-30 星期一" in block
    assert "禁止自行推算" in block
    assert format_query_anchors([]) == ""
    assert format_query_anchors(resolve_query_anchors("去北京", TODAY)) == ""
