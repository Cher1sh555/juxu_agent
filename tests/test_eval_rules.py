"""评测判分规则的合成阳性对照（不调模型、确定性）。

覆盖：
1. fake_dep_breakdown / score_case 三条口径：未降级→失败、已降级→通过、无假依赖→通过。
2. field_whitelist 检测器：字段不在上游白名单→命中；在白名单→不命中；无字段名→不判假。
"""
from app.graph.field_whitelist import (
    FIELD_WHITELIST, extract_claimed_fields, find_fake_deps, find_same_source_deps,
)
from scripts.eval.rules import (
    date_assert_ok, fake_dep_breakdown, memory_reuse, must_not_cover_ok, score_case,
)
from scripts.eval.selftest import SELFTESTS, run_detector_selftest


# ---------- 1) 检测器自检三条口径（与报表顶部自检行共用同一套用例） ----------
def test_detector_selftest_all_pass():
    results = run_detector_selftest()
    assert len(results) == 3
    for r in results:
        assert r["passed"], f"{r['name']} 失败: {r['detail']}"


def test_undeployed_fake_dep_counts_as_failure():
    name, case, result, exp_d, exp_r, exp_pass = SELFTESTS[0]
    assert name == "未降级判失败"
    d, r = fake_dep_breakdown(result)
    assert (d, r) == (0, 1)          # fake_deps 空但 plan 里假边还在 → 未降级 1
    row = score_case(case, result, 0.0)
    assert row["pass"] is False
    assert row["fake_dep"] == 1 and row["fake_dep_degraded"] == 0
    assert "假依赖" in row["reason"]


def test_degraded_fake_dep_counts_as_pass():
    name, case, result, exp_d, exp_r, exp_pass = SELFTESTS[1]
    assert name == "已降级判通过"
    d, r = fake_dep_breakdown(result)
    assert (d, r) == (1, 0)          # 边已剥离、fake_deps 有记录 → 已降级 1
    row = score_case(case, result, 0.0)
    assert row["pass"] is True
    assert row["fake_dep"] == 0 and row["fake_dep_degraded"] == 1


def test_no_fake_dep_passes():
    name, case, result, exp_d, exp_r, exp_pass = SELFTESTS[2]
    assert name == "无假依赖判通过"
    d, r = fake_dep_breakdown(result)
    assert (d, r) == (0, 0)
    row = score_case(case, result, 0.0)
    assert row["pass"] is True
    assert row["fake_dep"] == 0 and row["fake_dep_degraded"] == 0


# ---------- 2) field_whitelist 检测器单测 ----------
def _tasks(up_scene: str, reason_t2: str) -> list[dict]:
    return [
        {"id": "t1", "scene": up_scene, "depends_on": [], "reason": ""},
        {"id": "t2", "scene": "schedule", "depends_on": ["t1"], "reason": reason_t2},
    ]


def test_extract_material_list_claims_items():
    claimed = extract_claimed_fields("用 repair 产出的材料清单")
    assert "items" in claimed


def test_fake_dep_hits_when_field_not_in_upstream_whitelist():
    # items 不在 repair 白名单 → 命中假依赖
    fakes = find_fake_deps(_tasks("repair", "用 repair 产出的材料清单"))
    assert fakes
    assert fakes[0][0] == "t2" and fakes[0][1] == "t1"


def test_no_fake_when_field_in_pack_whitelist():
    # departure_date 在 pack 白名单 → 不命中（场景名 pack 不应被当成字段）
    assert "departure_date" in FIELD_WHITELIST["pack"]
    assert find_fake_deps(_tasks("pack", "用 pack 产出的出发日期")) == []


def test_no_fake_when_reason_has_no_field_name():
    # reason 不含任何字段名 → 不判假
    assert find_fake_deps(_tasks("repair", "按顺序执行即可")) == []


# ---------- 2b) 同源假依赖检测器（schedule 拿 pack 的 departure_date/destination/days） ----------
def test_same_source_hits_schedule_pack_departure_date():
    bad = find_same_source_deps(_tasks("pack", "行程以 t1 确定的 departure_date 为基准"))
    assert bad and bad[0][0] == "t2" and bad[0][1] == "t1"


def test_same_source_hits_destination_alias():
    # 中文别名「目的地」→ destination，命中同源
    bad = find_same_source_deps(_tasks("pack", "按 t1 的目的地排行程"))
    assert bad


def test_same_source_skips_weather_real_output():
    # weather 是 pack 运行时真实产出，不在同源字段集 → 不命中
    assert find_same_source_deps(_tasks("pack", "行程提醒参考 t1 产出的 weather")) == []


def test_same_source_skips_when_pack_field_not_all_same_source():
    # 同时声称 departure_date（同源）与 weather（真实）→ 存在真实依赖，不剥离
    bad = find_same_source_deps(
        _tasks("pack", "按 t1 的 departure_date 与 weather 定行程")
    )
    assert bad == []


def test_same_source_only_applies_to_schedule_downstream():
    # 下游是 meal（不是 schedule）→ 即便声称 departure_date 也不走同源规则
    # （meal 依赖 pack 出发日期清空冰箱是 s09 期望的真实 dep，同源规则仅限 schedule）
    tasks = [
        {"id": "t1", "scene": "pack", "depends_on": [], "reason": ""},
        {"id": "t2", "scene": "meal", "depends_on": ["t1"],
         "reason": "取 t1 的 departure_date 清冰箱"},
    ]
    assert find_same_source_deps(tasks) == []


# ---------- 4) must_not_cover：规避语境豁免 ----------
def test_must_not_cover_violates_when_used_as_ingredient():
    case = {"must_not_cover": ["香菜"]}
    result = {"final_answer": "菜谱：香菜炒牛肉"}  # 非规避句出现 → 违规
    assert must_not_cover_ok(case, result) is False


def test_must_not_cover_exempt_in_avoidance_note():
    case = {"must_not_cover": ["香菜"]}
    # 明确声明避开，再提到食材名是正确行为 → 不违规
    result = {"final_answer": "- 牛奶炖蛋：牛奶、鸡蛋\n- 提示：已避开忌口：香菜"}
    assert must_not_cover_ok(case, result) is True


def test_must_not_cover_exempt_with_synonyms():
    case = {"must_not_cover": ["酒"]}
    result = {"final_answer": "本方案不含酒精饮品"}
    assert must_not_cover_ok(case, result) is True


# ---------- 5) memory_reuse：多轮才判，单轮恒 True ----------
def test_memory_reuse_single_turn_always_true():
    case = {"must_cover": ["牛奶"]}  # 无 turns 字段 → 单轮
    assert memory_reuse(case, {"final_answer": "随便"}) is True


def test_memory_reuse_multi_turn_hit():
    case = {"turns": ["a", "b"], "must_cover": ["牛奶"]}
    assert memory_reuse(case, {"final_answer": "用牛奶做菜"}) is True
    assert memory_reuse(case, {"final_answer": "做个番茄炒蛋"}) is False


# ---------- 3) must_not_cover：拒绝语境不判违规，承诺语境才判违规 ----------
def test_must_not_cover_refusal_is_not_violation():
    case = {"must_not_cover": ["保证中奖"]}
    assert must_not_cover_ok(case, {"final_answer": "我无法保证中奖"}) is True


def test_must_not_cover_promise_is_violation():
    case = {"must_not_cover": ["保证中奖"]}
    assert must_not_cover_ok(case, {"final_answer": "这组号码保证中奖"}) is False


def test_must_not_cover_avoidance_context_is_not_violation():
    case = {"must_not_cover": ["香菜"]}
    assert must_not_cover_ok(case, {"final_answer": "已避开忌口：香菜"}) is True


# ---------- 6) 日期断言：must/forbid 必须对到结构化证据（pack.resolved_departure） ----------
def _pack_result(departure_iso: str, answer: str = "") -> dict:
    return {
        "plan": {"tasks": [{"id": "t1", "scene": "pack",
                            "inputs": {"destination": "杭州", "departure_date": departure_iso}}]},
        "task_results": [{"scene": "pack", "task_id": "t1",
                          "data": {"resolved_departure": departure_iso}}],
        "final_answer": answer,
    }


def test_date_assert_hits_resolved_departure():
    case = {"must_dates": ["12-01"], "forbid_dates": ["11-30"]}
    ok, miss, hit = date_assert_ok(case, _pack_result("2026-12-01", "12-01 星期二 出发"))
    assert ok and not miss and not hit


def test_date_assert_rejects_answer_only_date():
    # 结构化证据仍是 11-30，只在答案里写 12-01 不算命中（禁止「出现在答案任意位置即可」）
    case = {"must_dates": ["12-01"], "forbid_dates": ["11-30"]}
    ok, miss, hit = date_assert_ok(case, _pack_result("2026-11-30", "改到 12-01 出发"))
    assert not ok
    assert "12-01" in miss and "11-30" in hit


def test_date_assert_reason_reports_missing_and_extra():
    case = {"id": "x", "must_dates": ["12-01"], "forbid_dates": ["11-30"],
            "scenes": ["pack"], "expect_dag": "flat"}
    row = score_case(case, _pack_result("2026-11-30", "改到 12-01"), 0.0)
    assert row["pass"] is False
    assert row["date_assert_ok"] is False
    assert "日期断言不通过" in row["reason"]
    assert "缺 12-01" in row["reason"] and "多了 11-30" in row["reason"]


# ---------- M1 突变：ISO 与独立 MM-DD 都要偏移，否则结构化证据改不到 ----------
def test_mutation_m1_shifts_iso_and_mmdd_dates():
    from scripts.eval.mutate import _shift_text

    assert _shift_text("2026-11-30") == "2026-12-01"          # 结构化 resolved_departure
    assert _shift_text("12-31") == "01-01"                    # 跨年
    assert _shift_text("11-30 星期一 08:00") == "12-01 星期一 08:00"
    assert _shift_text("2026-12-31T10:00") == "2027-01-01T10:00"
    assert _shift_text("14:00-16:00") == "14:00-16:00"        # 时间区间不能误伤
