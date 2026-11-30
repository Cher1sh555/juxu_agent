"""事件覆盖校验 + conflicts 语义去重的离线测试（不调用 LLM）。

- coverage_check：用户提到的事件没进时间线 → 自动补「待补充安排」。
- semantic_dedup：同类别+同事件+同维度只留最完整一条。
"""
from datetime import date

from app.graph.nodes.coverage_check import (
    coverage_check,
    extract_events,
    semantic_dedup,
)
from app.graph.nodes.schedule import sanitize_schedule
from app.schemas.scenes import ScheduleItem, SchedulePlan

TODAY = date(2026, 11, 26)


def _plan(items, conflicts=None):
    return SchedulePlan(
        conflicts=conflicts or [],
        plan=[ScheduleItem(task=t, slot=s) for t, s in items],
        tips=[],
    )


# ---------- extract_events ----------
def test_extract_events_dedups_longer_keyword():
    evs = extract_events("周四社团会，下周一考试，约了人吃饭")
    keys = [e.key for e in evs]
    assert "社团会" in keys
    assert "会" not in keys   # 长词优先，「社团会」不拆出「会」
    assert "考试" in keys
    assert "约" in keys


def test_extract_events_includes_time_anchor_in_label():
    evs = extract_events("周四早八考试")
    exam = next(e for e in evs if e.key == "考试")
    assert "考试" in exam.label
    assert "早八" in exam.label   # 左侧时间锚并入展示标签


# ---------- coverage_check ----------
def test_coverage_missing_event_gets_added():
    # 输出里完全没有「考试」→ 必须补出待补充安排
    p = _plan([("杭州出差出发", "11-30 星期一 上午")])
    out = coverage_check(p, "周四早八考试，下周一去杭州出差")
    assert any("待补充安排" in c and "考试" in c for c in out.conflicts), out.conflicts


def test_coverage_present_in_plan_not_added():
    p = _plan([("早八考试", "12-03 星期四 08:00"), ("杭州出差", "11-30 星期一 上午")])
    out = coverage_check(p, "周四早八考试，下周一去杭州出差")
    assert not any("待补充安排" in c for c in out.conflicts)


def test_coverage_present_in_conflicts_not_added():
    p = _plan(
        [("杭州出差", "11-30 星期一 上午")],
        conflicts=["待确认：11-26 早八考试已过，是否已考"],
    )
    out = coverage_check(p, "周四早八考试，下周一去杭州出差")
    assert not any("待补充安排" in c and "考试" in c for c in out.conflicts)


def test_coverage_supplement_takes_priority_over_old_conflicts():
    # 模型给了 3 条旧冲突，coverage 补「考试」应挤掉一条旧冲突（P0 覆盖优先）
    p = _plan([("杭州出差", "11-30 星期一 上午")], conflicts=["旧冲突一", "旧冲突二", "旧冲突三"])
    p = coverage_check(p, "周四早八考试，下周一去杭州出差")
    out = sanitize_schedule(p)
    assert any("待补充安排" in c and "考试" in c for c in out.conflicts), out.conflicts
    assert len(out.conflicts) <= 3


# ---------- semantic_dedup ----------
def test_semantic_dedup_keeps_longest_same_event_dim():
    conflicts = [
        "缺失信息：杭州出差出发时刻",
        "缺失信息：11-30 杭州出差的出发时刻与返程",
    ]
    out = semantic_dedup(conflicts)
    assert len(out) == 1
    assert "返程" in out[0]   # 留更完整的一条


def test_semantic_dedup_keeps_different_dim():
    conflicts = [
        "缺失信息：杭州出差出发时刻",
        "缺失信息：杭州出差返程日期",
    ]
    assert len(semantic_dedup(conflicts)) == 2


def test_semantic_dedup_keeps_different_categories():
    conflicts = [
        "待确认：考试已过",
        "待补充安排：考试（未进入时间线，请确认时间）",
    ]
    assert len(semantic_dedup(conflicts)) == 2
