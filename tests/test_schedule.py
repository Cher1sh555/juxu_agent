"""日程输出的离线护栏测试：不调用真实 LLM，直接构造 SchedulePlan。

- check_schedule：日期/星期/时刻校验 + 过去项下沉（app/graph/nodes/schedule_check.py）。
- sanitize_schedule：假设→缺失信息（禁止双重前缀） + conflicts/plan 上限裁剪。
"""
from datetime import date, datetime

from app.graph.nodes.query_dates import resolve_query_anchors
from app.graph.nodes.schedule import sanitize_schedule
from app.graph.nodes.schedule_check import _task_weekdays, check_schedule
from app.schemas.scenes import ScheduleItem, SchedulePlan
from app.timectx import _WEEKDAY_CN, calendar_table, parse_slot_date, today_date

TODAY = date(2026, 11, 26)  # 星期四（与 env 今天一致）
QUERY = (
    "这周三下午交作业，晚上社团会，周四早八考试，"
    "另外下周一要去杭州出差，帮我排一下并准备行李"
)
ANCHORS = resolve_query_anchors(QUERY, TODAY)


def _plan(tasks_slots, conflicts=None, tips=None) -> SchedulePlan:
    return SchedulePlan(
        conflicts=list(conflicts or []),
        plan=[ScheduleItem(task=t, slot=s) for t, s in tasks_slots],
        tips=list(tips or []),
    )


def _finalize(p, today=TODAY, now=None):
    """模拟 schedule_node 的两步收尾：check → sanitize。"""
    return sanitize_schedule(check_schedule(p, today, now=now), today)


# ---------- P0：日期已过 → 下沉到 conflicts（待确认），不进 plan 主干 ----------
def test_past_dated_item_sinks_out_of_plan_and_into_conflicts():
    p = _plan([
        ("交作业", "11-20 星期四 下午"),  # 已过去 6 天 → 下沉
        ("考试", "11-27 星期五 08:00"),    # 未来 → 保留
    ])
    out = check_schedule(p, TODAY)

    for item in out.plan:
        d = parse_slot_date(item.slot, today=TODAY)
        assert d is not None and d >= TODAY, f"过去项残留: {item.slot}"
    assert [i.task for i in out.plan] == ["考试"]
    assert any("待确认" in c and "交作业" in c for c in out.conflicts)


# ---------- P0：星期错位 → 以日期为准改正星期文字，记 warning ----------
def test_weekday_mismatch_is_corrected_by_date():
    # 11-27 实际是星期五，但 slot 错写成星期四
    p = _plan([("开会", "11-27 星期四 下午")])
    out = check_schedule(p, TODAY)

    item = out.plan[0]
    assert item.slot == "11-27 星期五 下午", item.slot  # 日期不动，只改星期文字
    assert any("校验修正" in c and "星期五" in c for c in out.conflicts)


def test_weekday_matches_date_is_left_untouched():
    p = _plan([("开会", "11-27 星期五 下午")])
    out = check_schedule(p, TODAY)
    assert out.plan[0].slot == "11-27 星期五 下午"
    assert not any("校验修正" in c for c in out.conflicts)


# ---------- P0：只有星期X → 回填「M-D 星期X」；本周已过则取下个周期 ----------
def test_weekday_only_slot_gets_date_backfilled():
    p = _plan([
        ("开会", "星期五 下午"),  # 本周周五 11-27（未过）
        ("出差", "星期一 上午"),  # 本周周一已过 → 下周一 11-30
    ])
    out = check_schedule(p, TODAY)

    slots = {i.task: i.slot for i in out.plan}
    assert slots["开会"] == "11-27 星期五 下午"
    assert slots["出差"] == "11-30 星期一 上午"


def test_weekday_only_today_is_kept():
    # 今天是星期四，slot 只有「星期四」→ 回填 11-26 星期四，保留
    p = _plan([("开会", "星期四 下午")])
    out = check_schedule(p, TODAY, now=datetime(2026, 11, 26, 10, 0))
    assert out.plan[0].slot == "11-26 星期四 下午"
    assert not any("待确认" in c for c in out.conflicts)


# ---------- P0：日期是今天但时刻已过 → 下沉为待确认 ----------
def test_today_time_passed_sinks_to_conflicts():
    now = datetime(2026, 11, 26, 15, 0)  # 下午 3 点
    p = _plan([
        ("早会", "11-26 星期四 上午"),   # 上午截止 12:00，已过 → 下沉
        ("报告", "11-26 星期四 10:00"),  # 10:00 已过 → 下沉
        ("讨论", "11-26 星期四 下午"),   # 下午截止 18:00，未过 → 保留
        ("夜跑", "11-26 星期四 晚上"),   # 晚上不过期 → 保留
    ])
    out = check_schedule(p, TODAY, now=now)

    assert {i.task for i in out.plan} == {"讨论", "夜跑"}
    assert any("待确认" in c and "早会" in c for c in out.conflicts)
    assert any("待确认" in c and "报告" in c for c in out.conflicts)


def test_today_without_time_marker_is_kept():
    # 今天但没给具体时刻，不因时刻下沉
    p = _plan([("开会", "11-26 星期四")])
    out = check_schedule(p, TODAY, now=datetime(2026, 11, 26, 23, 0))
    assert [i.task for i in out.plan] == ["开会"]
    assert not any("待确认" in c for c in out.conflicts)


# ---------- P1：假设 → 缺失信息，但禁止「缺失信息：假设：」双重前缀 ----------
def test_assumption_item_gets_missing_info_without_double_prefix():
    p = _plan([("假设：12-02 从杭州返程", "12-02 星期三 下午")])
    out = sanitize_schedule(p, today=TODAY)

    assert any("缺失信息" in c and "12-02 从杭州返程" in c for c in out.conflicts)
    assert not any("缺失信息：假设：" in c for c in out.conflicts)
    assert any("假设" in i.task for i in out.plan)  # 假设项本身留在 plan


def test_existing_double_prefix_in_conflicts_is_normalized():
    # 模型自己写出的双重前缀，代码也要规范化成单层
    p = _plan([], conflicts=["缺失信息：假设：12-02 返程"])
    out = sanitize_schedule(p, today=TODAY)
    assert out.conflicts == ["缺失信息：12-02 返程"]


# ---------- P2：上限裁剪 + 安全信息优先 ----------
def test_conflicts_and_plan_caps_enforced():
    p = _plan(
        [(f"事{i}", "12-02 星期三 下午") for i in range(10)],
        conflicts=[f"旧冲突{i}" for i in range(5)],
    )
    out = sanitize_schedule(p, today=TODAY)
    assert len(out.conflicts) <= 3
    assert len(out.plan) <= 8


def test_safety_conflicts_prioritized_over_old_ones():
    p = _plan(
        [("假设：12-03 返程", "12-03 星期四 下午")],
        conflicts=["旧冲突1", "旧冲突2", "旧冲突3"],
    )
    out = _finalize(p)
    assert any("缺失信息" in c for c in out.conflicts)
    assert len(out.conflicts) <= 3


# ---------- 端到端：两步收尾后主干无过去项、星期全部与日期一致 ----------
def test_finalize_no_past_and_all_weekdays_consistent():
    p = _plan([
        ("已过", "11-20 星期四 下午"),
        ("错位", "11-27 星期四 下午"),  # 应改成星期五
        ("周一只", "星期一 上午"),       # 应回填 11-30 星期一
        ("未来", "12-02 星期三 下午"),
    ])
    out = _finalize(p)
    for item in out.plan:
        d = parse_slot_date(item.slot, today=TODAY)
        assert d is not None and d >= TODAY, f"过去项残留: {item.slot}"
        assert _WEEKDAY_CN[d.weekday()] in item.slot, f"星期与日期不一致: {item.slot}"


# ---------- P0：task 文本里的日期/星期也要校验，与 slot 冲突则改写或下沉 ----------
def test_task_weekday_conflicts_with_slot_is_handled():
    # task 写「周四」，但 slot 是 11-27（星期五）→ 冲突必须被处理：改写或下沉
    p = _plan([("周四早八考试", "11-27 星期五 上午")])
    out = check_schedule(p, TODAY)

    handled = False
    for item in out.plan:
        wds = _task_weekdays(item.task)
        slot_d = parse_slot_date(item.slot, today=TODAY)
        if not wds or (slot_d is not None and wds[0] == slot_d.weekday()):
            handled = True  # 已改写对齐
    if not out.plan:
        handled = True  # 已下沉
    assert handled, out


def test_task_date_conflicts_with_slot_is_rewritten():
    # task 写 11-30，slot 是 11-27 → 以 slot 为准改写 task 日期
    p = _plan([("11-30 交作业", "11-27 星期五 下午")])
    out = check_schedule(p, TODAY)
    item = out.plan[0]
    assert "11-30" not in item.task
    assert "11-27" in item.task


def test_task_with_two_contradictory_dates_sinks():
    # task 含 11-27 和 11-30 两个矛盾日期 → 无法安全改写，整条下沉
    p = _plan([("11-27 和 11-30 都要考试", "11-27 星期五 上午")])
    out = check_schedule(p, TODAY)
    assert not out.plan
    assert any("待确认" in c and "矛盾" in c for c in out.conflicts)


def test_task_internal_date_weekday_mismatch_sinks():
    # task 内 11-27（实际周五）却写「周四」→ 自相矛盾，下沉
    p = _plan([("11-27 周四考试", "11-27 星期五 上午")])
    out = check_schedule(p, TODAY)
    assert not out.plan
    assert any("待确认" in c for c in out.conflicts)


# ---------- P1：缺失信息 ≤ 2，其余配额留给待确认 ----------
def test_missing_info_capped_at_two():
    p = _plan([
        ("假设：12-02 返程", "12-02 星期三 下午"),
        ("假设：12-03 出发", "12-03 星期四 上午"),
        ("假设：12-04 回来", "12-04 星期五 上午"),
    ], conflicts=["待确认：某事已过"])
    out = sanitize_schedule(p, today=TODAY)
    miss = [c for c in out.conflicts if c.startswith("缺失信息")]
    assert len(miss) <= 2
    assert len(out.conflicts) <= 3
    # 至少留一条配额给待确认
    assert any(c.startswith("待确认") for c in out.conflicts)


def test_conflicts_deduped():
    p = _plan([], conflicts=["待确认：交作业已过", "待确认：交作业已过", "待确认：考试已过"])
    out = sanitize_schedule(p, today=TODAY)
    assert out.conflicts.count("待确认：交作业已过") == 1


# ---------- 日历对照表格式 ----------
def test_calendar_table_starts_today_and_5_cols():
    tbl = calendar_table(days=14)
    lines = tbl.splitlines()
    assert lines[0].startswith(f"{today_date():%m-%d} ")
    # 14 天 = 5 + 5 + 4 → 3 行，前两行满 5 列（4 个分隔符）
    assert len(lines) == 3
    assert lines[0].count(" | ") == 4
    assert lines[1].count(" | ") == 4


# ---------- P0：query_dates 锚点强制对齐 —— 用户说死的日期，模型排错必须拉回 ----------
def test_anchor_date_forces_slot_back_to_user_specified_day():
    # 模型把「下周一去杭州」排到 12-07 → 锚点拉回 11-30
    p = _plan([("出发去杭州出差", "12-07 星期一 08:00")])
    out = check_schedule(p, TODAY, anchors=ANCHORS)
    slots = [i.slot for i in out.plan]
    assert slots and all("11-30" in s for s in slots), out
    assert not any("12-07" in s for s in slots)


def test_anchor_weekday_prevents_wrong_weekday_in_slot():
    # 模型把「周四早八考试」排到 11-27 星期五 → 必须改成周四（11-26 或 12-03），绝不能是 11-27
    p = _plan([("早八考试，提前到场", "11-27 星期五 07:30-09:00")])
    out = check_schedule(p, TODAY, now=datetime(2026, 11, 26, 7, 0), anchors=ANCHORS)
    if out.plan:
        d = parse_slot_date(out.plan[0].slot, today=TODAY)
        assert d is not None and d.weekday() == 3, out.plan[0].slot  # 周四
        assert "11-27" not in out.plan[0].slot
    else:
        # 今天时刻已过 → 下沉为待确认，同样合规（不得是 11-27）
        assert any("待确认" in c for c in out.conflicts)


def test_anchor_past_date_sinks_when_model_moves_it_future():
    # 用户说「这周三交作业」=11-25（已过），模型挪到 12-02 → 不得放行，下沉为待确认
    p = _plan([("交作业", "12-02 星期三 下午")])
    out = check_schedule(p, TODAY, anchors=ANCHORS)
    assert not out.plan
    assert any("待确认" in c and "这周三" in c for c in out.conflicts)


def test_anchor_leaves_correctly_placed_item_untouched():
    # 模型已经把杭州排对 11-30 → 锚点不改写
    p = _plan([("出发去杭州出差", "11-30 星期一 08:00")])
    out = check_schedule(p, TODAY, anchors=ANCHORS)
    assert out.plan and out.plan[0].slot == "11-30 星期一 08:00"
    assert not any("待确认" in c for c in out.conflicts)


# ---------- P0：时间线排序 + 准备早于出发 ----------
def test_plan_sorted_ascending_by_date_and_period():
    # 故意乱序：日期倒序 + 同日时段倒序 → 输出必须严格升序
    p = _plan([
        ("事C", "12-02 星期三 下午"),
        ("事A下午", "11-30 星期一 下午"),
        ("事B", "11-26 星期四 上午"),
        ("事A上午", "11-30 星期一 上午"),
    ])
    out = check_schedule(p, TODAY, now=datetime(2026, 11, 26, 0, 0))  # 固定时刻，避免真实时钟下沉今天的项
    assert [i.slot for i in out.plan] == [
        "11-26 星期四 上午",
        "11-30 星期一 上午",
        "11-30 星期一 下午",
        "12-02 星期三 下午",
    ]


def test_prep_after_departure_same_day_moved_to_prev_day():
    # 11-30 上午出发，行李打包排在同日下午 → 打包必须前移到 11-29
    p = _plan([
        ("杭州出差出发", "11-30 星期一 上午"),
        ("杭州出差行李打包", "11-30 星期一 下午"),
    ])
    out = check_schedule(p, TODAY, now=datetime(2026, 11, 26, 9, 0))
    by_task = {i.task: i.slot for i in out.plan}
    assert "11-29" in by_task["杭州出差行李打包"], by_task
    assert "11-30" in by_task["杭州出差出发"]
    prep_d = parse_slot_date(by_task["杭州出差行李打包"], today=TODAY)
    dep_d = parse_slot_date(by_task["杭州出差出发"], today=TODAY)
    assert prep_d < dep_d


def test_prep_before_departure_unchanged():
    # 打包已经在出发前一天 → 不得改动
    p = _plan([
        ("杭州出差行李打包", "11-29 星期日 下午"),
        ("杭州出差出发", "11-30 星期一 上午"),
    ])
    out = check_schedule(p, TODAY, now=datetime(2026, 11, 26, 9, 0))
    by_task = {i.task: i.slot for i in out.plan}
    assert "11-29" in by_task["杭州出差行李打包"]
    assert "11-30" in by_task["杭州出差出发"]


# ---------- 已过期时间点必须给出「下个同星期X」替代建议 ----------
def test_past_dated_sink_suggests_next_same_weekday():
    # 11-25 星期三已过 → 建议下个星期三 12-02
    p = _plan([("交作业", "11-25 星期三 下午")])
    out = check_schedule(p, TODAY)
    assert not out.plan
    c = out.conflicts[0]
    assert "待确认" in c and "交作业" in c
    assert "是否指" in c
    assert "12-02" in c and "星期三" in c


def test_today_time_passed_sink_suggests_next_week():
    # 今天 11-26 星期四上午已过 → 建议下个星期四 12-03
    now = datetime(2026, 11, 26, 15, 0)
    p = _plan([("早会", "11-26 星期四 上午")])
    out = check_schedule(p, TODAY, now=now)
    c = out.conflicts[0]
    assert "是否指" in c and "12-03" in c and "星期四" in c


# ---------- P0：紧急动作移出时间线，单独成「⚠️ 立即」冲突行 ----------
def test_urgent_action_moved_out_of_timeline_into_conflict():
    # 紧急项被移出时间线，时间线只剩普通项；紧急信息进 conflicts（不丢失）
    p = _plan([
        ("买生料带", "11-30 星期一 上午"),
        ("关阀止水", "11-30 星期一 下午"),
    ])
    out = check_schedule(p, TODAY)
    assert [i.task for i in out.plan] == ["买生料带"]
    urgent = [c for c in out.conflicts if c.startswith("⚠️ 立即")]
    assert len(urgent) == 1 and "关阀止水" in urgent[0]


def test_urgent_moved_out_regardless_of_day():
    # 跨天也一样：紧急项不进时间线，只在冲突里提示
    p = _plan([
        ("买生料带", "11-30 星期一 上午"),
        ("关阀止水", "12-01 星期二 上午"),
    ])
    out = check_schedule(p, TODAY)
    assert [i.slot for i in out.plan] == ["11-30 星期一 上午"]
    assert any(c.startswith("⚠️ 立即") and "关阀止水" in c for c in out.conflicts)


def test_multiple_urgent_items_all_moved_out():
    # 多个紧急项全部移出；时间线为空（不含任何紧急动作）
    p = _plan([
        ("关阀止水", "11-30 星期一 下午"),
        ("拔电断电", "11-30 星期一 上午"),
    ])
    out = check_schedule(p, TODAY)
    assert out.plan == []
    urgent = [c for c in out.conflicts if c.startswith("⚠️ 立即")]
    assert len(urgent) == 2


# ---------- 新增：s13 场景（傍晚报修 + 中午检查 + 下午采购） ----------
def test_s13_urgent_move_keeps_timeline_ascending():
    p = _plan([
        ("联系物业或维修师傅报修", "11-26 星期四 傍晚"),
        ("检查漏水点并拍照记录", "11-26 星期四 中午"),
        ("采购生料带等维修材料", "11-26 星期四 下午"),
    ])
    out = check_schedule(p, TODAY, now=datetime(2026, 11, 26, 0, 0))
    # 紧急（报修）移出后，时间线严格升序：中午 → 下午
    assert [i.slot for i in out.plan] == ["11-26 星期四 中午", "11-26 星期四 下午"]
    urgent = [c for c in out.conflicts if c.startswith("⚠️ 立即")]
    assert len(urgent) == 1 and "报修" in urgent[0]


# ---------- P2：同一时间槽相邻去重（slot 完全相同才合并，task 用「；」连接） ----------
def test_same_slot_adjacent_items_merged():
    p = _plan([
        ("备菜", "11-30 星期一 18:00"),
        ("淘米", "11-30 星期一 18:00"),   # 同槽相邻 → 合并为一条
    ])
    out = check_schedule(p, TODAY)
    assert len(out.plan) == 1, out.plan
    assert out.plan[0].slot == "11-30 星期一 18:00"
    assert "备菜" in out.plan[0].task and "淘米" in out.plan[0].task
    assert "；" in out.plan[0].task


def test_three_items_two_same_slot_merge_only_adjacent():
    p = _plan([
        ("备菜", "11-30 星期一 18:00"),
        ("淘米", "11-30 星期一 18:00"),
        ("出锅", "11-30 星期一 19:00"),
    ])
    out = check_schedule(p, TODAY)
    assert len(out.plan) == 2                    # 前两条合并，第三条保留
    assert out.plan[0].slot == "11-30 星期一 18:00"
    assert "；" in out.plan[0].task


def test_different_slots_not_merged():
    p = _plan([
        ("备菜", "11-30 星期一 18:00"),
        ("出锅", "11-30 星期一 19:00"),
    ])
    out = check_schedule(p, TODAY)
    assert len(out.plan) == 2
