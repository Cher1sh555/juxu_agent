"""日程输出的代码级校验器：在 schedule 节点返回前调用，不依赖模型自觉。

集中处理日期 / 星期 / 时刻三类硬错误：
1. slot 日期早于今天 → 从 plan 移除，转成 conflicts 的「待确认：…」。
2. slot 同时给了日期与星期X 但两者不一致 → 以日期为准重算星期，改正 slot 文字，
   并记一条「校验修正：…」warning（不改日期，只改星期文字）。
3. slot 只有星期X 没有日期 → 按 today 算出本周该星期X，已过则取下个周期，
   回填成「M-D 星期X」格式。
4. 日期是今天且 slot 含具体时刻，而当前时刻已过该时段 → 同样下沉「待确认」。

比较逻辑单一来源：日期比较归一到 date（不含时刻），时刻比较单独走 time，
避免「同一天被时区分量干扰判成过去」。
"""
import logging
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.graph.nodes.query_dates import DateAnchor
from app.schemas.scenes import ScheduleItem, SchedulePlan
from app.timectx import _ROLLOVER_DAYS, _WEEKDAY_CN, parse_slot_date, today_date

_SHANGHAI = ZoneInfo("Asia/Shanghai")

# juxu 根 logger 级别为 INFO；单独放开本节点 debug，让排序兜底日志落到 logs/agent.log
logger = logging.getLogger("juxu.schedule")
logger.setLevel(logging.DEBUG)

# 星期X → weekday() 下标（0=周一 … 6=周日）；「天」「日」都算周日
_WCHAR_TO_IDX = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
_WEEKDAY_TOKEN_RE = re.compile(r"星期([一二三四五六日天])")

# 具体时刻：HH:MM 或 HH:MM-HH:MM
_TIME_RANGE_RE = re.compile(r"(\d{1,2}):(\d{2})\s*[-~–]\s*(\d{1,2}):(\d{2})")
_TIME_RE = re.compile(r"(\d{1,2}):(\d{2})")


def _weekday_idx(slot: str) -> int | None:
    m = _WEEKDAY_TOKEN_RE.search(slot or "")
    return _WCHAR_TO_IDX.get(m.group(1)) if m else None


def _weekday_date(today: date, target_idx: int) -> date:
    """本周该星期X；若已过去则取下个周期。"""
    d = today + timedelta(days=target_idx - today.weekday())
    if d < today:
        d += timedelta(days=7)
    return d


def _insert_date_prefix(slot: str, d: date) -> str:
    """只有星期X 的 slot 回填日期前缀：'星期五 下午' → '11-27 星期五 下午'。"""
    return f"{d.month:02d}-{d.day:02d} " + (slot or "")


def _correct_weekday_text(slot: str, correct_cn: str) -> str:
    """把 slot 里写错的「星期X」替换成正确的星期文字。"""
    return _WEEKDAY_TOKEN_RE.sub(correct_cn, slot or "", count=1)


# slot 开头的日期前缀：可选 YYYY- 然后 MM-DD
_SLOT_LEADING_DATE_RE = re.compile(r"^\s*(?:\d{4}-)?\d{1,2}-\d{1,2}")


def _set_slot_date(slot: str, new_d: date) -> str:
    """把 slot 开头的日期与紧随的星期文字改写成 new_d 对应值，保留时段文字。

    用于 query_dates 锚点强制对齐：用户说死的日期，模型排到别的日子时拉回。
    """
    text = slot or ""
    m = _SLOT_LEADING_DATE_RE.match(text)
    prefix = f"{new_d.month:02d}-{new_d.day:02d}"
    if m:
        text = text[:m.start()] + prefix + text[m.end():]
    else:
        text = prefix + (" " + text if text else "")
    correct = _WEEKDAY_CN[new_d.weekday()]
    wm = _WEEKDAY_TOKEN_RE.search(text)
    if wm:
        text = text[:wm.start()] + correct + text[wm.end():]
    else:
        text = re.sub(r"^(\s*\d{1,2}-\d{1,2})", r"\1 " + correct, text, count=1)
    return text


def _match_anchor(task: str, anchors: list[DateAnchor] | None) -> DateAnchor | None:
    """找到事项关键词出现在 task 里的第一个日期锚点（query_dates 解析用户原句得到）。"""
    if not anchors:
        return None
    for a in anchors:
        if a.matter and a.matter in (task or ""):
            return a
    return None


def _slot_end_time(slot: str) -> time | None:
    """返回该时段的结束时刻；当前时刻 ≥ 它视为「时段已过」。

    晚上类返回 None —— 今晚仍可执行，不因时刻下沉。无明确时刻也返回 None。
    """
    text = slot or ""
    m = _TIME_RANGE_RE.search(text)
    if m:
        h, mi = int(m.group(3)), int(m.group(4))
        if 0 <= h <= 23 and 0 <= mi <= 59:
            return time(h, mi)
    m = _TIME_RE.search(text)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        if 0 <= h <= 23 and 0 <= mi <= 59:
            return time(h, mi)
    if any(k in text for k in ("晚上", "夜晚", "夜里", "深夜")):
        return None
    if "下午" in text:
        return time(18, 0)
    if "中午" in text or "午间" in text:
        return time(13, 0)
    if "凌晨" in text:
        return time(6, 0)
    if any(k in text for k in ("上午", "早上", "早晨", "清晨")):
        return time(12, 0)
    return None


# task 是自由文本，星期可能写「周四」「星期四」「礼拜四」，日期可能写「11-27」。
# 必须带「星期/礼拜/周」前缀，避免误吞「十四号」里的裸「四」。
_TASK_WD_RE = re.compile(r"(?:星期|礼拜|周)([一二三四五六日天])")
_TASK_DATE_RE = re.compile(r"(\d{1,2})-(\d{1,2})")


def _task_weekdays(task: str) -> list[int]:
    return [_WCHAR_TO_IDX[m.group(1)] for m in _TASK_WD_RE.finditer(task or "")]


def _task_dates(task: str, today: date) -> list[tuple]:
    """task 里的 MM-DD 日期，返回 [(date, start, end), ...]；跨年回退规则同 parse_slot_date。"""
    res: list[tuple] = []
    for m in _TASK_DATE_RE.finditer(task or ""):
        try:
            dt = date(today.year, int(m.group(1)), int(m.group(2)))
        except ValueError:
            continue
        if dt < today and (today - dt).days > _ROLLOVER_DAYS:
            dt = date(today.year + 1, int(m.group(1)), int(m.group(2)))
        res.append((dt, m.start(), m.end()))
    return res


def _reconcile_task(task: str, slot_d, slot_wd, today: date):
    """校验 task 文本里的日期/星期是否自洽，并与 slot 对齐。

    返回 (new_task, None) 表示修正后可保留；返回 (task, reason) 表示需下沉。
    - task 内两个不同日期 / 两个不同星期 / 日期与星期互不匹配 → 无法安全改写，下沉。
    - task 单个日期或星期与 slot 冲突 → 以 slot 为准改写 task 对应部分。
    """
    dates = _task_dates(task, today)
    wds = _task_weekdays(task)

    if len({d for d, _, _ in dates}) > 1:
        return task, "task 含两个互相矛盾的日期"
    if len(set(wds)) > 1:
        return task, "task 含两个互相矛盾的星期"
    if dates and wds and dates[0][0].weekday() != wds[0]:
        return task, "task 内日期与星期不符"

    new_task = task
    if dates and slot_d is not None and dates[0][0] != slot_d:
        _, s, e = dates[0]
        new_task = new_task[:s] + f"{slot_d.month:02d}-{slot_d.day:02d}" + new_task[e:]
    if wds and slot_wd is not None and wds[0] != slot_wd:
        m = _TASK_WD_RE.search(new_task)
        if m:
            new_task = new_task[:m.start()] + _WEEKDAY_CN[slot_wd] + new_task[m.end():]
    return new_task, None


# ---------- 时序：排序 + 准备早于出发 ----------
# 时段词 → 代表分钟数，用于无精确时刻时的排序（与 HH:MM 同尺度）
_PERIOD_MINUTES = {
    "凌晨": 360, "早上": 360, "早晨": 360, "清晨": 360,
    "上午": 540,
    "中午": 720, "午间": 720,
    "下午": 840,
    "傍晚": 1020,
    "晚上": 1140, "夜晚": 1140, "夜里": 1140, "深夜": 1140,
}


def _slot_sort_key(slot: str, today: date) -> tuple:
    """plan 排序键：(日期 ordinal, 分钟数)。无日期排最后，无时刻默认中午。"""
    d = parse_slot_date(slot, today=today)
    date_key = d.toordinal() if d else (today + timedelta(days=365)).toordinal()
    m = _TIME_RE.search(slot or "")
    if m:
        time_key = int(m.group(1)) * 60 + int(m.group(2))
    else:
        time_key = 720  # 默认中午
        for k, v in _PERIOD_MINUTES.items():
            if k in (slot or ""):
                time_key = v
                break
    return (date_key, time_key)


# 出发/提交类动作 vs 准备/打包类动作
_DEP_RE = re.compile(r"出发|提交|赴|上机|上车|动身|前往|起飞")
_PREP_RE = re.compile(r"准备|打包|整理|收拾|装箱")

# P0 紧急动作：止血/停用类必须排在当天最前，早于任何采购/整理类动作
_URGENT_RE = re.compile(r"关阀|断水|断电|断气|止水|停用|报修|拔电|撤离")


def _is_urgent(task: str) -> bool:
    return bool(_URGENT_RE.search(task or ""))


def _associated(prep_task: str, dep_task: str) -> bool:
    """准备项与出发项是否关联（同一事项）：共享事件关键词，或一准备一出发。"""
    from app.graph.nodes.coverage_check import _event_of  # 局部导入避免循环
    pe, de = _event_of(prep_task), _event_of(dep_task)
    if pe and de and pe == de:
        return True
    return bool(_PREP_RE.search(prep_task)) and bool(_DEP_RE.search(dep_task))


def _enforce_prep_before_departure(
    kept: list, sink: list, today: date, now: datetime
) -> tuple[list, list]:
    """准备/打包 不得晚于关联的 出发/提交/赴：违例则前移到出发前一天，无法前移则下沉。"""
    deps = [it for it in kept if _DEP_RE.search(it.task or "")]
    if not deps:
        return kept, sink

    new_kept: list = []
    for it in kept:
        task = it.task or ""
        slot = it.slot or ""
        if _PREP_RE.search(task) and not _DEP_RE.search(task):
            dep = next((d for d in deps if _associated(task, d.task or "")), None)
            if dep is not None:
                d_dep = parse_slot_date(dep.slot, today=today)
                if d_dep is not None and _slot_sort_key(slot, today) >= _slot_sort_key(dep.slot, today):
                    target = d_dep - timedelta(days=1)
                    if target >= today:
                        new_slot = _set_slot_date(slot, target)
                        # 前移到今天时，若该时段已过同样下沉
                        if target == today:
                            end = _slot_end_time(new_slot)
                            if end is not None and now.time() >= end:
                                sink.append(
                                    f"待确认：{task}（应早于 {dep.task}，但出发前一天 "
                                    f"{target:%m-%d} 的时段已过，请确认何时完成）"
                                )
                                continue
                        new_kept.append(ScheduleItem(task=task, slot=new_slot))
                        continue
                    sink.append(
                        f"待确认：{task}（应早于 {dep.task}，但出发前已无可用日期，"
                        f"请确认何时完成）"
                    )
                    continue
        new_kept.append(it)
    return new_kept, sink


def check_schedule(
    plan: SchedulePlan,
    today: date,
    now: datetime | None = None,
    anchors: list[DateAnchor] | None = None,
) -> SchedulePlan:
    """确定性校验：修正 slot 文字、下沉过去项到 conflicts。返回新的 SchedulePlan。

    now 仅用于「今天时刻已过」判定，默认取 Asia/Shanghai 当前时刻；测试可注入。
    anchors 是 query_dates 从用户原句解析出的「事项→日期」锚点：用户说死的日期，
    模型排到别的日子时强制拉回；用户指定的日期已过去则下沉为待确认。
    本函数只做校验与下沉，不做 conflicts/plan 数量裁剪（由 sanitize_schedule 负责）。
    """
    # 日期分量必须走 today_date()（可能被 JUXU_TODAY 冻结），否则冻结今天后
    # 「今天时刻已过」会拿真实日期的时刻去比冻结日期，语义割裂；时刻仍用真实时钟。
    now = now or datetime.combine(today_date(), datetime.now(_SHANGHAI).time(), _SHANGHAI)
    sink: list[str] = []      # 待确认（过去项 / 今天时刻已过）
    warnings: list[str] = []  # 校验修正（星期错位）
    kept: list[ScheduleItem] = []

    for item in plan.plan:
        slot = item.slot or ""
        task = item.task or ""
        d = parse_slot_date(slot, today=today)
        wd_idx = _weekday_idx(slot)

        # 情形3：只有星期X、没有日期 → 回填成「M-D 星期X」
        if d is None and wd_idx is not None:
            d = _weekday_date(today, wd_idx)
            slot = _insert_date_prefix(slot, d)
        # 情形2：日期与星期都给了但不一致 → 以日期为准改正星期文字，不改日期
        elif d is not None and wd_idx is not None and wd_idx != d.weekday():
            correct_cn = _WEEKDAY_CN[d.weekday()]
            slot = _correct_weekday_text(slot, correct_cn)
            warnings.append(
                f"校验修正：{task} 的 slot 星期与日期不一致，已按日期修正为 {correct_cn}"
            )

        # 用户原句的日期锚点优先级最高：模型排到别的日子一律拉回（query_dates 已算好）
        anchor = _match_anchor(item.task, anchors)
        if anchor is not None:
            if anchor.kind == "date":
                target = anchor.date
                if d is None or d != target:
                    if target < today:
                        sink.append(
                            f"待确认：{item.task}（用户说「{anchor.expr}」对应 "
                            f"{target:%m-%d} {_WEEKDAY_CN[target.weekday()]}，早于今天 "
                            f"{today:%m-%d}，请确认是否已过或顺延）"
                        )
                        continue
                    d = target
                    slot = _set_slot_date(slot, d)
            else:  # weekday：只约束星期，slot 星期不对就改成「该星期、≥今天」的那一天
                if d is None or d.weekday() != anchor.weekday_idx:
                    d = _weekday_date(today, anchor.weekday_idx)
                    slot = _set_slot_date(slot, d)

        # slot 现已自洽；以 slot 为权威，对齐 task 文本里的日期/星期
        slot_wd = d.weekday() if d is not None else None
        task, task_sink = _reconcile_task(task, d, slot_wd, today)
        if task_sink:
            sink.append(f"待确认：{item.task}（{task_sink}，与 slot 日期不符，请确认）")
            continue

        # 情形1/4：判定是否已过 —— 日期归一比较；今天再单独比时刻
        is_past = False
        reason = ""
        if d is not None and d < today:
            is_past = True
            reason = f"{d:%m-%d} 早于今天 {today:%m-%d}"
        elif d is not None and d == today:
            end = _slot_end_time(slot)
            if end is not None and now.time() >= end:
                is_past = True
                reason = f"今天 {slot} 的时段已过（当前 {now:%H:%M}）"

        if is_past:
            suggestion = ""
            if d is not None:
                # 下个同星期X：从事件日期起 +7 天起算，推到 ≥ 今天；禁止模型自行推算，代码层算好
                nxt = d + timedelta(days=7)
                while nxt < today:
                    nxt += timedelta(days=7)
                suggestion = f"；是否指 {nxt:%m-%d} {_WEEKDAY_CN[nxt.weekday()]}？"
            sink.append(f"待确认：{item.task}（{reason}，请确认是否已过或顺延{suggestion}）")
            continue
        kept.append(ScheduleItem(task=task, slot=slot))

    # 时序约束：准备/打包 必须早于关联的 出发/提交/赴
    kept, sink = _enforce_prep_before_departure(kept, sink, today, now)
    # 按 日期 + 紧急优先 + 时段 升序输出：同一天内含紧急动作的条目排最前，
    # 早于任何采购/整理类动作；时段只在同优先级内决定先后。
    def _sort_key(it):
        dk, tk = _slot_sort_key(it.slot, today)
        # 紧急分量保留但已不再生效：紧急项在函数末尾被整体移出时间线（见下方「⚠️ 立即」）
        return (dk, 0 if _is_urgent(it.task) else 1, tk)
    kept.sort(key=_sort_key)

    # P2 同一时间槽去重：slot 完全相同的相邻条目合并为一条，task 文本用「；」连接，
    # 避免同一晚出现两行几乎重复的安排（排序后同槽必然相邻）。
    deduped: list[ScheduleItem] = []
    for it in kept:
        if deduped and deduped[-1].slot == it.slot:
            deduped[-1] = ScheduleItem(
                task=f"{deduped[-1].task}；{it.task}", slot=it.slot,
            )
        else:
            deduped.append(it)
    kept = deduped

    # 兜底校验：同一天内若存在紧急项，第一项必须是紧急项；否则记 warning
    by_day: dict = {}
    for it in kept:
        d = parse_slot_date(it.slot, today=today)
        by_day.setdefault(d, []).append(it)
    for items in by_day.values():
        if any(_is_urgent(i.task) for i in items) and not _is_urgent(items[0].task):
            warnings.append(
                f"校验修正：{items[0].task} 应让位于同日紧急动作（关阀/断水/断电等），"
                f"但未能重排到最前，请确认"
            )

    # 最终排序兜底：紧急动作前移、同槽合并、锚点拉回等前置调整之后，
    # 再次保证整体按 日期 + 紧急优先 + 时段 升序，杜绝顺序抖动（如 s14）。
    _before = [it.slot for it in kept]
    kept.sort(key=_sort_key)
    _after = [it.slot for it in kept]
    logger.debug("[schedule] sorted before=%s after=%s", _before, _after)

    # 紧急动作移出时间线，单独成行：时间线要求严格升序，而紧急项按定义会被提到当天最前，
    # 二者天然冲突。这里把紧急项转成「⚠️ 立即」冲突文本（信息不丢，coverage_check 读 conflicts）。
    urgent_items = [it for it in kept if _is_urgent(it.task)]
    kept = [it for it in kept if not _is_urgent(it.task)]
    urgent_conflicts = [
        f"⚠️ 立即：{it.task}（原计划 {it.slot}，建议现在就做）" for it in urgent_items
    ]

    conflicts = urgent_conflicts + sink + warnings + list(plan.conflicts)
    return SchedulePlan(conflicts=conflicts, plan=kept, tips=plan.tips)
