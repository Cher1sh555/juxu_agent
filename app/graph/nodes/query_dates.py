"""把用户原句里的相对日期解析成绝对日期锚点。

模型自行推算「下周一 / 这周三 / 周四」对应哪一天不可靠，所以在代码里算好：
- 注入给模型（format_query_anchors），让它直接照抄，不再自己算；
- 交给 check_schedule 强制对齐：用户说死的日期，模型不得排到别的日子。

解析口径（今天 = 周四 11-26）：
- 这周三 → 11-25（本周三）
- 下周一 → 11-30（下周一）
- 周四（裸） → 本周四 = 今天 11-26（weekday 约束，可顺延到下周同等星期）
- 明天 / 后天 → 相对今天
- MM-DD → 当年，跨年回退同 timectx
"""
import re
from dataclasses import dataclass
from datetime import date, timedelta

from app.timectx import _WEEKDAY_CN

_W2I = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
_PUNCT = "，。、；！？,.;!?…"
_TIME_WORDS = ["下午", "上午", "晚上", "中午", "凌晨", "早八", "早上", "早晨", "深夜", "夜里", "夜晚"]
_AUX = ["要去", "要", "去", "的", "了", "和", "与", "及", "或", "帮", "我", "一下", "并"]


@dataclass
class DateAnchor:
    date: date
    weekday_idx: int
    kind: str          # "date"=具体那一天；"weekday"=裸周X，只约束星期
    matter: str        # 事项关键词，如 "交作业" / "杭州出差" / "考试"
    expr: str          # 原始表达，如 "下周一"


def _this_week_monday(today: date) -> date:
    return today - timedelta(days=today.weekday())


def _resolve_mmdd(m: int, d: int, today: date) -> date:
    dt = date(today.year, m, d)
    if dt < today and (today - dt).days > 180:
        dt = date(today.year + 1, m, d)
    return dt


# (regex, 解析函数 match,today -> date|None, expr 生成函数 match -> str, kind)
_REGEXES = [
    (re.compile(r"大后天"), lambda m, t: t + timedelta(3), lambda m: "大后天", "date"),
    (re.compile(r"后天"), lambda m, t: t + timedelta(2), lambda m: "后天", "date"),
    (re.compile(r"明天"), lambda m, t: t + timedelta(1), lambda m: "明天", "date"),
    (re.compile(r"今天"), lambda m, t: t, lambda m: "今天", "date"),
    (re.compile(r"下下周([一二三四五六日天])"),
     lambda m, t: _this_week_monday(t) + timedelta(days=_W2I[m.group(1)] + 14),
     lambda m: "下下周" + m.group(1), "date"),
    (re.compile(r"下周([一二三四五六日天])"),
     lambda m, t: _this_week_monday(t) + timedelta(days=_W2I[m.group(1)] + 7),
     lambda m: "下周" + m.group(1), "date"),
    (re.compile(r"(这|本)周([一二三四五六日天])"),
     lambda m, t: _this_week_monday(t) + timedelta(days=_W2I[m.group(2)]),
     lambda m: m.group(0), "date"),
    (re.compile(r"周([一二三四五六日天])"),
     lambda m, t: t + timedelta(days=(_W2I[m.group(1)] - t.weekday()) % 7),
     lambda m: "周" + m.group(1), "weekday"),
    (re.compile(r"(\d{1,2})-(\d{1,2})"),
     lambda m, t: _resolve_mmdd(int(m.group(1)), int(m.group(2)), t),
     lambda m: m.group(0), "date"),
]


def _strip_leading(text: str, words: list[str]) -> str:
    s = text
    changed = True
    while changed:
        changed = False
        for w in words:
            if s.startswith(w):
                s = s[len(w):]
                changed = True
    return s


def _extract_matter(q: str, start: int, next_start: int) -> str:
    """从 q[start:] 里抽取事项关键词：到下一个日期锚点 / 标点 / 12 字截断。"""
    end = min(next_start, len(q))
    seg = q[start:end]
    # 先跳过开头的标点，再截到第一个后续标点——避免「下周一，帮我…」被紧跟的逗号
    # 截成空串（matter<2 → 该日期锚点被丢弃，下游拿不到出发日期、不查天气）。
    seg = seg.lstrip(_PUNCT)
    for i, ch in enumerate(seg):
        if ch in _PUNCT:
            seg = seg[:i]
            break
    seg = seg.strip()
    seg = _strip_leading(seg, _TIME_WORDS)
    seg = _strip_leading(seg, _AUX)
    seg = seg.strip()
    return seg[:12]


def resolve_query_anchors(raw_query: str, today: date) -> list[DateAnchor]:
    """解析用户原句，返回日期锚点列表（按出现顺序，去重）。"""
    q = raw_query or ""
    found: list[tuple[int, int, date, str, str]] = []  # (start, end, date, expr, kind)
    for regex, resolver, expr_fn, kind in _REGEXES:
        for m in regex.finditer(q):
            d = resolver(m, today)
            if d is None:
                continue
            found.append((m.start(), m.end(), d, expr_fn(m), kind))

    # 按起点升序、同起点长的优先；丢弃被更长匹配包含的短匹配
    found.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    kept: list[tuple[int, int, date, str, str]] = []
    for rec in found:
        s, e, _, _, _ = rec
        if kept and s < kept[-1][1]:
            continue  # 落在上一个保留匹配内部，跳过
        kept.append(rec)

    anchors: list[DateAnchor] = []
    seen: set[tuple] = set()
    for i, (s, e, d, expr, kind) in enumerate(kept):
        next_start = kept[i + 1][0] if i + 1 < len(kept) else len(q)
        matter = _extract_matter(q, e, next_start)
        if len(matter) < 2:
            continue
        key = (kind, d, matter)
        if key in seen:
            continue
        seen.add(key)
        anchors.append(DateAnchor(date=d, weekday_idx=d.weekday(), kind=kind,
                                  matter=matter, expr=expr))
    return anchors


def format_query_anchors(anchors: list[DateAnchor]) -> str:
    """注入给模型的日期解析块；无锚点返回空串。"""
    if not anchors:
        return ""
    lines = ["【本句日期解析（已算好，直接照抄到 slot，禁止自行推算）】"]
    for a in anchors:
        lines.append(
            f"- {a.expr}（{a.matter}）→ {a.date.month:02d}-{a.date.day:02d} "
            f"{_WEEKDAY_CN[a.weekday_idx]}"
        )
    return "\n".join(lines)
