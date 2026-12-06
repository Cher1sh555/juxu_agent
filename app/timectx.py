"""注入给大模型的「今天」日期锚点，以及日程 slot 的日期解析。

让模型把相对时间（这周三 / 下周一 / 后天 / 月底）换算成绝对日期，
避免它凭印象猜今天是几号。planner 与所有场景节点的 SystemMessage 都要追加。

日程的「过去项下沉」自检也集中在这里：调用方只读语义化的比较结果，
不散落字符串切片（见经验：日期派生规则应单点集中）。
"""
import logging
import os
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

logger = logging.getLogger("juxu.timectx")

_WEEKDAY_CN = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
_SHANGHAI = ZoneInfo("Asia/Shanghai")

# slot 形如 "12-02 星期三 下午" / "12-02 星期三 14:00-16:00" / "2026-12-02 星期一 上午"
_FULL_DATE = re.compile(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})")
_MONTH_DAY = re.compile(r"^\s*(\d{1,2})-(\d{1,2})")
# 无年份的 MM-DD 若按当前年份算已超过这么多天以前，视为跨年（指下一年）
_ROLLOVER_DAYS = 180


def real_today_date() -> date:
    """不受 JUXU_TODAY 影响的真实今天（Asia/Shanghai），供报表展示对照。"""
    return datetime.now(_SHANGHAI).date()


def _frozen_today() -> date | None:
    """若环境变量 JUXU_TODAY（ISO YYYY-MM-DD）设置且可解析，返回该 date；否则 None。

    解析失败只 warning 并回退 None（让 today_date 走真实时钟），绝不抛异常。
    每次调用都重读环境变量，不缓存，确保 run_eval 在 main() 里设置后立即生效。
    """
    raw = os.environ.get("JUXU_TODAY")
    if not raw:
        return None
    try:
        return date.fromisoformat(raw.strip())
    except (ValueError, TypeError):
        logger.warning("JUXU_TODAY=%r 解析失败，回退真实时钟", raw)
        return None


def today_is_frozen() -> bool:
    """JUXU_TODAY 是否生效（设置且解析成功）。"""
    return _frozen_today() is not None


def today_date() -> date:
    """Asia/Shanghai 的今天；若设置了 JUXU_TODAY 则冻结到该日期（评测可复现）。"""
    frozen = _frozen_today()
    return frozen if frozen is not None else real_today_date()


def today_line() -> str:
    """返回形如 '今天：2026-11-26 星期四（Asia/Shanghai）' 的一行。

    日期与星期同源（都来自 today_date()），冻结时一起变，不再单独 datetime.now()。
    """
    d = today_date()
    return f"今天：{d:%Y-%m-%d} {_WEEKDAY_CN[d.weekday()]}（Asia/Shanghai）"


def parse_slot_date(slot: str, today: date | None = None) -> date | None:
    """从日程 slot 里解析出日期，供「是否早于今天」比对。

    - 带年份 "2026-12-02" → 直接解析。
    - 仅 "12-02" → 默认当年；若按当年算已远早于今天（跨年场景，如 12 月底写 "01-05"），
      则取下一年同一天，避免把下一年的近期安排误判为过去。
    - 没有日期前缀 → 返回 None（无法判定，交由调用方决定是否保留）。
    """
    ref = today or today_date()
    text = slot or ""
    m = _FULL_DATE.match(text)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = _MONTH_DAY.match(text)
        if not m:
            return None
        month, day = int(m.group(1)), int(m.group(2))
        year = ref.year
    try:
        parsed = date(year, month, day)
    except ValueError:
        return None
    # 仅 MM-DD 时才做跨年回退；带年份的不猜测
    if not _FULL_DATE.match(text) and parsed < ref and (ref - parsed).days > _ROLLOVER_DAYS:
        parsed = date(year + 1, month, day)
    return parsed


# 模型自行推算「日期↔星期」不可靠，注入一张从今天起的对照表，让它照抄。
_CALENDAR_INSTRUCTION = (
    "凡涉及日期，必须从上表照抄，禁止自行推算星期与日期的对应关系；"
    "用户说「下周一/周四早八」时，先在上表里找到对应那一天再抄写。"
)


def calendar_table(days: int = 14, cols: int = 5) -> str:
    """从今天起连续 days 天的「MM-DD 星期X」对照表，每行 cols 列，用 ' | ' 分隔。

    例（今天 11-26 周四）：
        11-26 星期四 | 11-27 星期五 | 11-28 星期六 | 11-29 星期日 | 11-30 星期一
        12-01 星期二 | 12-02 星期三 | 12-03 星期四 | ...
    """
    start = today_date()
    rows: list[str] = []
    row: list[str] = []
    for i in range(days):
        d = start + timedelta(days=i)
        row.append(f"{d.month:02d}-{d.day:02d} {_WEEKDAY_CN[d.weekday()]}")
        if len(row) == cols:
            rows.append(" | ".join(row))
            row = []
    if row:
        rows.append(" | ".join(row))
    return "\n".join(rows)


def calendar_block(days: int = 14) -> str:
    """注入给模型的完整日历上下文：对照表 + 照抄指令。"""
    return f"【未来{days}天日期对照表】\n{calendar_table(days)}\n{_CALENDAR_INSTRUCTION}"
