"""检测器自检：合成用例（不调模型），验证 fake_dep_breakdown / score_case 判分口径。

被 tests/test_eval_rules.py（pytest 断言）与 scripts/eval/run_eval.py（报表顶部自检行）
共用，保证「单测断言」与「报表自检」口径一致。只做加法，不改单轮判分。
"""
from scripts.eval.rules import fake_dep_breakdown, score_case


def _case(cid: str, expect_dag: str = "flat") -> dict:
    return {
        "id": cid, "scenes": [], "must_cover": [], "must_not_cover": [],
        "expect_dag": expect_dag,
    }


def _result_undeployed() -> dict:
    """未降级：plan 里 t2(schedule) dep=['t1']，reason 引用 repair 没有的 items；
    fake_deps 为空（executor 没剥离）→ 应判失败。"""
    tasks = [
        {"id": "t1", "scene": "repair", "depends_on": [], "reason": ""},
        {"id": "t2", "scene": "schedule", "depends_on": ["t1"],
         "reason": "用 repair 产出的材料清单"},
    ]
    return {
        "plan": {"tasks": tasks, "user_goal": "g"},
        "fake_deps": [], "task_results": [], "final_answer": "", "failed": False,
    }


def _result_degraded() -> dict:
    """已降级：plan 里 t2 dep=[]（executor 已剥离假边），fake_deps 记录了 (t2,t1,'items')
    → 应判通过，报表列已降级 1 条。"""
    tasks = [
        {"id": "t1", "scene": "repair", "depends_on": [], "reason": ""},
        {"id": "t2", "scene": "schedule", "depends_on": [], "reason": ""},
    ]
    return {
        "plan": {"tasks": tasks, "user_goal": "g"},
        "fake_deps": [("t2", "t1", "items")],
        "task_results": [], "final_answer": "", "failed": False,
    }


def _result_clean() -> dict:
    """无假依赖：plan 无边、fake_deps 空 → (0, 0)，判通过。"""
    tasks = [
        {"id": "t1", "scene": "repair", "depends_on": [], "reason": ""},
        {"id": "t2", "scene": "schedule", "depends_on": [], "reason": ""},
    ]
    return {
        "plan": {"tasks": tasks, "user_goal": "g"},
        "fake_deps": [], "task_results": [], "final_answer": "", "failed": False,
    }


# (名称, case, result, 期望 degraded, 期望 remaining, 期望 pass)
# 未降级用例 expect_dag="dep"：只破坏「假依赖」一条规则，其余指标保持通过，
# 确保失败原因唯一指向假依赖（隔离触发点）。
SELFTESTS = [
    ("未降级判失败", _case("self_undeployed", expect_dag="dep"), _result_undeployed(), 0, 1, False),
    ("已降级判通过", _case("self_degraded", expect_dag="flat"), _result_degraded(), 1, 0, True),
    ("无假依赖判通过", _case("self_clean", expect_dag="flat"), _result_clean(), 0, 0, True),
]


def run_detector_selftest() -> list[dict]:
    """跑 3 个合成用例，返回 [{name, passed, detail}, ...]。不调模型。"""
    out: list[dict] = []
    for name, case, result, exp_d, exp_r, exp_pass in SELFTESTS:
        d, r = fake_dep_breakdown(result)
        row = score_case(case, result, 0.0)
        ok = (d == exp_d and r == exp_r and row["pass"] == exp_pass)
        if not exp_pass:
            # 失败用例要求 reason 明确指向假依赖，而非被其它指标拦截
            ok = ok and ("假依赖" in (row.get("reason") or ""))
        else:
            # 通过用例要求已降级数正确落到 row（报表列口径）
            ok = ok and row.get("fake_dep_degraded") == exp_d
        detail = (f"breakdown=({d},{r}) expected=({exp_d},{exp_r}) "
                  f"pass={row['pass']} expected={exp_pass} "
                  f"reason={row.get('reason') or '通过'}")
        out.append({"name": name, "passed": ok, "detail": detail})
    return out
