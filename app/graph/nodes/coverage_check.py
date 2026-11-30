"""事件覆盖校验 + conflicts 语义去重：不依赖模型自觉。

coverage_check：用户原句里明确提到的事件（作业/考试/会/出差/… 等动词名词，
外加「周X / 下周一 / 明天」等时间锚修饰），若 plan 的 slot/task 与 conflicts
都没提到，自动补一条「待补充安排：<event>（未进入时间线，请确认时间）」。

semantic_dedup：conflicts 里同一「类别 + 事件 + 缺失维度」的多条表述，只留最完整的一条，
不能靠模型自觉不重复。
"""
import re
from dataclasses import dataclass

from app.schemas.scenes import SchedulePlan

# 事件触发词：越长越靠前，正则 alternation 在同一位置优先匹配长的，
# 这样「社团会」不会被拆成「会」、「约会」不会被拆成「约」。
_EVENT_KEYWORDS = [
    "社团会", "会考", "会议", "约会", "聚餐", "面试", "答辩", "报告会", "汇报会",
    "作业", "考试", "出差", "截止", "值班", "打卡", "报告", "汇报",
    "看病", "就医", "取件", "快递", "接机", "送机", "搬家", "理发", "赴约",
    "会", "约",
]
_EVENT_RE = re.compile("|".join(_EVENT_KEYWORDS))

# 向左并入标签的时间锚：周X / 下周一 / 明天 / MM-DD / 早八 / 时段词
_TIME_ANCHOR_RE = re.compile(
    r"(?:下下?周|这?周|本?周)[一二三四五六日天]"
    r"|明天|后天|大后天|今天"
    r"|\d{1,2}-\d{1,2}"
    r"|早八|凌晨|早上|早晨|清晨|上午|中午|午间|下午|傍晚|晚上|夜晚|夜里|深夜"
)
_PUNCT_RE = re.compile(r"^[，。、；！？,.;!?\s]+")

# conflicts 语义去重：缺失维度词（长的先匹配）
_DIM_WORDS = sorted(
    ["返程日期", "出发时刻", "返程", "出发", "时刻", "时间", "日期", "地点", "天数", "行程", "方式"],
    key=len, reverse=True,
)
_CATEGORY_PREFIXES = ("待补充安排", "待确认", "缺失信息", "校验修正")


@dataclass
class Event:
    key: str    # 匹配到的事件关键词，用于存在性匹配与去重身份
    label: str  #  enriched 展示短语（关键词 + 左侧最近时间锚）


def _label_with_anchor(query: str, s: int, e: int) -> str:
    """把关键词左侧最近的时间锚并入展示标签，让补条更可读（「早八考试」而非「考试」）。"""
    window = query[max(0, s - 12):s]
    last = None
    for m in _TIME_ANCHOR_RE.finditer(window):
        last = m
    start = (max(0, s - 12) + last.start()) if last else s
    label = query[start:e]
    label = _PUNCT_RE.sub("", label)
    return label or query[s:e]


def extract_events(query: str) -> list[Event]:
    """从用户原句抽取显式事件（按出现顺序，关键词去重）。"""
    events: list[Event] = []
    seen: set[str] = set()
    for m in _EVENT_RE.finditer(query or ""):
        key = m.group(0)
        if key in seen:
            continue
        seen.add(key)
        events.append(Event(key=key, label=_label_with_anchor(query, m.start(), m.end())))
    return events


def coverage_check(plan: SchedulePlan, query: str) -> SchedulePlan:
    """用户提到的事件必须出现在时间线或 conflicts 里；缺失则补「待补充安排」。

    存在性用子串匹配（事件关键词出现在任一 plan task/slot 或任一 conflict 文本里即算覆盖）。
    本函数只补条、不裁剪，数量上限由 sanitize_schedule 负责。
    """
    events = extract_events(query)
    if not events:
        return plan

    text = " ".join(
        (getattr(it, "task", "") or "") + " " + (getattr(it, "slot", "") or "")
        for it in plan.plan
    )
    text += " " + " ".join(plan.conflicts or [])

    added: list[str] = []
    existing = list(plan.conflicts or [])
    for ev in events:
        if ev.key in text:
            continue
        msg = f"待补充安排：{ev.label}（未进入时间线，请确认时间）"
        if msg not in existing and msg not in added:
            added.append(msg)

    if not added:
        return plan
    return SchedulePlan(
        conflicts=list(plan.conflicts) + added,
        plan=list(plan.plan),
        tips=list(plan.tips),
    )


def _category(c: str) -> str:
    for p in _CATEGORY_PREFIXES:
        if c.startswith(p):
            return p
    return ""


def _event_of(text: str) -> str:
    for kw in _EVENT_KEYWORDS:  # 已按长度降序，长的先命中
        if kw in text:
            return kw
    return ""


def _dim_of(text: str) -> str:
    for w in _DIM_WORDS:
        if w in text:
            return w
    return ""


def semantic_dedup(conflicts: list[str]) -> list[str]:
    """conflicts 语义去重：同「类别 + 事件 + 缺失维度」只留最完整（最长）的一条。

    类别不同（如「待确认：考试已过」vs「待补充安排：考试」）不互相去重。
    """
    seen: set[str] = set()
    uniq: list[str] = []
    for c in conflicts or []:
        if c not in seen:
            seen.add(c)
            uniq.append(c)

    best: dict[tuple, int] = {}   # (category, event, dim) -> index in uniq
    drop: set[int] = set()
    for i, c in enumerate(uniq):
        cat = _category(c)
        ev = _event_of(c)
        dim = _dim_of(c)
        if not ev:
            continue
        key = (cat, ev, dim)
        if key in best:
            j = best[key]
            if len(c) > len(uniq[j]):
                drop.add(j)
                best[key] = i
            else:
                drop.add(i)
        else:
            best[key] = i
    return [c for i, c in enumerate(uniq) if i not in drop]
