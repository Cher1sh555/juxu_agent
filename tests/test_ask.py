"""ask 暂停追问：blocking 缺失时先问一句，补充轮直接执行。

全部离线（不调 LLM）：路由是纯函数；ask_node 只读 state。
"""
from app.graph import builder
from app.graph.nodes import ask

_PLAN_WITH_BLOCKING = {
    "tasks": [{"id": "t1", "scene": "pack", "depends_on": [], "inputs": {}, "reason": "准备行李"}],
    "user_goal": "准备出差行李",
    "missing": [
        {"task_id": "t1", "field": "destination", "question": "去哪个城市、大概几天？", "blocking": True}
    ],
}

_PLAN_NO_MISSING = {
    "tasks": [{"id": "t1", "scene": "meal", "depends_on": [], "inputs": {}, "reason": "做饭"}],
    "user_goal": "做饭",
    "missing": [],
}


# ---------- 1) 有 blocking missing → 路由到 ask，且不调 executor（executor 设为一旦调用即抛错） ----------
def test_blocking_missing_routes_to_ask_without_executor(monkeypatch):
    monkeypatch.setattr(builder, "plan_node", lambda state: {"plan": _PLAN_WITH_BLOCKING})

    def _boom(state):
        raise AssertionError("blocking missing 时不应进入 executor")

    monkeypatch.setattr(builder, "executor_node", _boom)
    g = builder.build_graph()
    out = g.invoke({"query": "我要出差，帮我准备行李", "messages": []})

    assert "去哪个城市、大概几天？" in out["final_answer"]
    assert out["task_results"] == []


# ---------- 2) 无 missing → 路由到 executor ----------
def test_no_missing_routes_to_executor():
    assert builder.route_after_plan({"plan": _PLAN_NO_MISSING}) == "executor"


# ---------- 3) 有 prev_plan（补充轮）→ 即使仍带 blocking missing 也进 executor，不死循环 ----------
def test_prev_plan_supplement_turn_goes_to_executor():
    state = {
        "plan": _PLAN_WITH_BLOCKING,
        "prev_plan": {"tasks": [], "user_goal": "", "awaiting_input": True},
    }
    assert builder.route_after_plan(state) == "executor"


# ---------- 4) ask_node 输出含 question 原文，task_results 为空、plan 标记等待补充 ----------
def test_ask_node_returns_question_and_empty_results():
    out = ask.ask_node({"plan": dict(_PLAN_WITH_BLOCKING)})
    assert "去哪个城市、大概几天？" in out["final_answer"]
    assert out["final_answer"].startswith("要排出行还得知道：")
    assert out["task_results"] == []
    assert out["plan"]["awaiting_input"] is True


def _plan(tasks, blocking_ids):
    return {
        "tasks": [{"id": tid, "scene": sc, "depends_on": list(deps), "inputs": {}, "reason": ""}
                  for tid, sc, deps in tasks],
        "missing": [{"task_id": i, "field": "doc_text", "question": "能把原文发我吗？",
                     "blocking": True} for i in blocking_ids],
        "user_goal": "",
    }


# ---------- 5) doc 缺原文但还有独立任务 → 不整体暂停，进 executor 并行 ----------
def test_doc_blocking_with_independent_task_routes_to_executor():
    plan = _plan([("t1", "doc", []), ("t2", "pack", [])], ["t1"])
    assert builder.route_after_plan({"plan": plan}) == "executor"


# ---------- 6) 其它任务依赖被阻塞的 doc → 仍走 ask，避免抢跑 ----------
def test_doc_blocking_with_dependent_task_still_asks():
    plan = _plan([("t1", "doc", []), ("t2", "schedule", ["t1"])], ["t1"])
    assert builder.route_after_plan({"plan": plan}) == "ask"


# ---------- 7) 纯 doc 计划仍走 ask（保持原来的追问体验） ----------
def test_doc_only_blocking_still_asks():
    plan = _plan([("t1", "doc", [])], ["t1"])
    assert builder.route_after_plan({"plan": plan}) == "ask"
