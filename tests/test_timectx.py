"""可冻结的「今天」：JUXU_TODAY 让评测可复现。

today_date / today_line / calendar_table 必须同源；未冻结时回退真实时钟。
"""
from datetime import date

from app.timectx import calendar_table, today_date, today_is_frozen, today_line


def test_frozen_today_overrides_real_clock(monkeypatch):
    monkeypatch.setenv("JUXU_TODAY", "2026-11-26")
    assert today_is_frozen() is True
    assert today_date() == date(2026, 11, 26)
    # 日期与星期同源：2026-11-26 是星期四
    assert "2026-11-26 星期四" in today_line()
    # 日历对照表首格 = 今天
    first_cell = calendar_table().splitlines()[0].split(" | ")[0]
    assert first_cell == "11-26 星期四"


def test_frozen_today_invalid_falls_back(monkeypatch):
    # 解析失败 → warning 后回退真实时钟，绝不抛异常
    monkeypatch.setenv("JUXU_TODAY", "not-a-date")
    assert today_is_frozen() is False
    real = today_date()
    assert abs((real - date.today()).days) <= 1


def test_unset_env_uses_real_today(monkeypatch):
    monkeypatch.delenv("JUXU_TODAY", raising=False)
    assert today_is_frozen() is False
    # 与系统本地日期差 ≤1 天（上海时区 vs 系统时区可能跨日）
    assert abs((today_date() - date.today()).days) <= 1
