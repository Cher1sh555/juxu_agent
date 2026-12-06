"""Executor 验收：Kahn 分层调度、并发、上游产物流动、失败传播、端到端。

不消耗 API：用注入的 node_map 或 monkeypatch 的 get_structured_llm 替代真实模型。
"""
import time

import pytest

from app.graph.executor import execute_plan
from app.schemas.plan import Task, TaskPlan


def _plan(tasks):
    return TaskPlan(user_goal="g", tasks=tasks).model_dump()


def _ok(scene, data):
    return {"task_results": [{"scene": scene, "data": data}]}


class _FakeRetriever:
    def invoke(self, query):
        return []


# ---- a) meal 依赖 pack：上游产物流动 + 执行顺序 ----
def test_a_meal_depends_on_pack_upstream_flows(monkeypatch):
    from app.graph.nodes import _common
    from app.schemas.scenes import MealPlan, PackPlan

    calls = []  # (schema_name, human_message_content)

    def fake(schema, temperature=0.0):
        class _S:
            def invoke(self, msgs):
                human = msgs[-1].content if msgs else ""
                calls.append((schema.__name__, human))
                if schema is PackPlan:
                    return PackPlan(items=[], reminders=[], weather_note="西安有雨")
                return MealPlan(recipes=[], shopping_list=[], expire_priority=[], note="done")
        return _S()

    monkeypatch.setattr(_common, "get_structured_llm", fake)
    monkeypatch.setattr(_common, "get_retriever", lambda scene: _FakeRetriever())

    plan = _plan([
        Task(id="t1", scene="pack", depends_on=[], inputs={}, reason="先定出发日"),
        Task(id="t2", scene="meal", depends_on=["t1"], inputs={},
             reason="取 t1 的 departure_date 清冰箱"),
    ])
    events = []
    out = execute_plan(plan, {"query": "x", "slots": {}}, events=events)

    # meal 被调用时，need 里已注入 upstream，且包含 pack 的 data
    meal_human = [c[1] for c in calls if c[0] == "MealPlan"][0]
    assert '"upstream"' in meal_human
    assert "西安有雨" in meal_human                       # pack 的产物真的流进了 meal

    # 执行顺序：pack 结束在前，meal 开始在后（分层保证）
    starts = {tid: ts for (ts, tid, ph, _) in events if ph == "start"}
    ends = {tid: ts for (ts, tid, ph, _) in events if ph == "end"}
    assert ends["t1"] < starts["t2"]

    # task_outputs 按 task id 索引成功结果
    assert out["task_outputs"]["t1"]["data"]["weather_note"] == "西安有雨"


# ---- b) 环 / 悬空依赖：抛 ValueError 带 id 链 ----
def test_b_cycle_raises_with_id_chain():
    plan = _plan([
        Task(id="t1", scene="meal", depends_on=["t2"], inputs={}, reason=""),
        Task(id="t2", scene="pack", depends_on=["t1"], inputs={}, reason=""),
    ])
    with pytest.raises(ValueError) as exc:
        execute_plan(plan, {"query": "x", "slots": {}})
    msg = str(exc.value)
    assert "t1" in msg and "t2" in msg                 # 带完整 id 链


def test_b_dangling_dep_raises_with_chain():
    plan = _plan([Task(id="t1", scene="meal", depends_on=["t99"], inputs={}, reason="")])
    with pytest.raises(ValueError) as exc:
        execute_plan(plan, {"query": "x", "slots": {}})
    msg = str(exc.value)
    assert "t1" in msg and "t99" in msg


# ---- c) 两层结构：第 0 层并发，第 1 层串行依赖 ----
def test_c_two_layer_concurrency():
    def slow(scene, data, sleep=0.2):
        def fn(state):
            time.sleep(sleep)
            return _ok(scene, data)
        return fn

    node_map = {
        "meal": slow("meal", {"note": "m"}),
        "pack": slow("pack", {"note": "p"}),
        "schedule": slow("schedule", {"note": "s"}, sleep=0.1),
    }
    plan = _plan([
        Task(id="t1", scene="meal", depends_on=[], inputs={}, reason=""),
        Task(id="t2", scene="pack", depends_on=[], inputs={}, reason=""),
        Task(id="t3", scene="schedule", depends_on=["t1", "t2"], inputs={},
             reason="按 t1 的 recipes 与 t2 的 weather 定日程"),
    ])

    t0 = time.time()
    events = []
    execute_plan(plan, {"query": "x", "slots": {}}, node_map=node_map, events=events)
    total = time.time() - t0

    starts = {tid: ts for (ts, tid, ph, _) in events if ph == "start"}
    ends = {tid: ts for (ts, tid, ph, _) in events if ph == "end"}

    # 第 0 层两任务并发：时间区间重叠（后开始的仍在对方结束前启动）
    assert max(starts["t1"], starts["t2"]) < min(ends["t1"], ends["t2"])
    # 总耗时明显小于串行和（0.2+0.2+0.1=0.5），并发后约 0.3
    assert total < 0.45
    # 第 1 层任务在两个上游都结束后才开始
    assert starts["t3"] >= ends["t1"] and starts["t3"] >= ends["t2"]

    print("\n[c] 执行日志：")
    for ts, tid, ph, info in events:
        print(f"  {ts - t0:6.3f}s  {tid:4s} {ph:8s} {info or ''}")


# ---- d) 一个任务失败：下游 skipped 带原因，无关任务照常成功 ----
def test_d_failure_skips_downstream():
    def boom(state):
        raise RuntimeError("模拟模型故障")

    node_map = {
        "pack": boom,                                            # t1 失败
        "meal": lambda state: _ok("meal", {"note": "should-not-run"}),  # t2 依赖 t1 → skipped
        "repair": lambda state: _ok("repair", {"issue": "ok"}),          # t3 无关 → 成功
    }
    plan = _plan([
        Task(id="t1", scene="pack", depends_on=[], inputs={}, reason=""),
        Task(id="t2", scene="meal", depends_on=["t1"], inputs={},
             reason="取 t1 的 departure_date 清冰箱"),
        Task(id="t3", scene="repair", depends_on=[], inputs={}, reason=""),
    ])
    events = []
    out = execute_plan(plan, {"query": "x", "slots": {}}, node_map=node_map, events=events)

    by_id = {r.get("task_id"): r for r in out["task_results"]}
    assert by_id["t1"]["status"] == "failed"
    assert by_id["t2"]["status"] == "skipped"
    assert "t1" in by_id["t2"]["reason"]                    # 原因带上游 id
    assert "data" in by_id["t3"] and by_id["t3"]["scene"] == "repair"  # 无关任务成功
    # failed 列表聚合了失败 + 跳过
    assert {f["task_id"] for f in out["failed"]} == {"t1", "t2"}

    print("\n[d] 执行日志：")
    for ts, tid, ph, info in events:
        print(f"  {tid:4s} {ph:8s} {info or ''}")


# ---- e) 端到端：假模型下 planner → executor → merge 跑通 ----
def test_e_end_to_end_planner_executor_merge(monkeypatch):
    from app.graph import builder
    from app.graph.nodes import _common
    from app.schemas.scenes import MealPlan

    plan = {
        "user_goal": "做饭",
        "tasks": [{"id": "t1", "scene": "meal", "depends_on": [], "inputs": {}, "reason": ""}],
    }
    monkeypatch.setattr(builder, "plan_node", lambda state: {"plan": plan})
    monkeypatch.setattr(_common, "get_retriever", lambda scene: _FakeRetriever())

    def fake(schema, temperature=0.0):
        class _S:
            def invoke(self, msgs):
                return MealPlan(
                    recipes=[{"name": "蛋炒饭", "use_ingredients": [], "steps": ["下饭翻炒"], "minutes": 10}],
                    shopping_list=[], expire_priority=[], note="",
                )
        return _S()

    monkeypatch.setattr(_common, "get_structured_llm", fake)

    g = builder.build_graph()
    result = g.invoke({"query": "冰箱有鸡蛋米饭", "messages": []})

    assert result["final_answer"]
    assert "蛋炒饭" in result["final_answer"]


# ---- f) stats：attempts 与真实模型调用次数一致（含重试） ----
def test_f_stats_attempts_matches_real_calls():
    from app.graph.nodes._common import run_scene_llm
    from app.schemas.scenes import MealPlan

    class _FakeLLM:
        def __init__(self):
            self.calls = 0

        def invoke(self, msgs):
            self.calls += 1
            if self.calls == 1:
                return None                       # 第 1 次返回 None → 触发重试
            return MealPlan(recipes=[], shopping_list=[], expire_priority=[], note="ok")

    fake_llm = _FakeLLM()

    def fake_node(state):
        plan = run_scene_llm(
            scene="meal", schema=MealPlan, need={"raw_query": "x"},
            rag_query=None, llm=fake_llm,
            events=state.get("events"), task_id=state.get("task_id"),
        )
        return {"task_results": [{"scene": "meal", "data": plan.model_dump()}]}

    plan = _plan([Task(id="t1", scene="meal", depends_on=[], inputs={}, reason="")])
    events = []
    out = execute_plan(plan, {"query": "x", "slots": {}}, node_map={"meal": fake_node}, events=events)

    assert fake_llm.calls == 2                     # 真实调用 2 次（1 次重试）
    assert out["stats"]["t1"]["attempts"] == fake_llm.calls == 2
    assert "seconds" in out["stats"]["t1"]
    # retry 事件确实写进了共享 events
    assert any(ph == "retry" for (_, _, ph, _) in events)


# ---- g) P0 假依赖：reason 声称 repair 不存在的 materials → 剥离边，降级并行 ----
def test_g_fake_dep_materials_stripped_and_runs_parallel():
    def slow(scene, data, sleep=0.2):
        def fn(state):
            time.sleep(sleep)
            return _ok(scene, data)
        return fn

    node_map = {
        "repair": slow("repair", {"steps": ["ok"]}),
        "schedule": slow("schedule", {"plan": []}, sleep=0.2),
    }
    # t2 声称要用 t1(repair) 的 materials —— repair 不产出该字段 → 假依赖
    plan = _plan([
        Task(id="t1", scene="repair", depends_on=[], inputs={}, reason="修水管"),
        Task(id="t2", scene="schedule", depends_on=["t1"], inputs={},
             reason="采购时间取决于 t1 产出的 materials"),
    ])
    events = []
    out = execute_plan(plan, {"query": "x", "slots": {}}, node_map=node_map, events=events)

    starts = {tid: ts for (ts, tid, ph, _) in events if ph == "start"}
    ends = {tid: ts for (ts, tid, ph, _) in events if ph == "end"}

    # 假依赖边被剥离 → t1/t2 落到同一层并发执行：时间区间重叠
    assert max(starts["t1"], starts["t2"]) < min(ends["t1"], ends["t2"])
    # events 里记了 fake_dep
    assert any(ph == "fake_dep" for (_, _, ph, _) in events), events
    # 两任务都成功：都在 task_outputs 里，且 failed 为空（无 skipped）
    assert set(out["task_outputs"]) == {"t1", "t2"}
    assert out["failed"] == []


# ---- h) P0 假依赖对照：合法字段（pack 的 departure_date）不得被剥离 ----
def test_h_legal_dep_not_stripped():
    def slow(scene, data, sleep=0.15):
        def fn(state):
            time.sleep(sleep)
            return _ok(scene, data)
        return fn

    node_map = {
        "pack": slow("pack", {"departure_date": "11-30"}),
        "schedule": slow("schedule", {"plan": []}),
    }
    # reason 声称 pack 的 weather —— pack 运行时真实产出、非同源，合法依赖保留
    plan = _plan([
        Task(id="t1", scene="pack", depends_on=[], inputs={}, reason="定行李"),
        Task(id="t2", scene="schedule", depends_on=["t1"], inputs={},
             reason="行程提醒参考 t1 产出的 weather"),
    ])
    events = []
    execute_plan(plan, {"query": "x", "slots": {}}, node_map=node_map, events=events)

    starts = {tid: ts for (ts, tid, ph, _) in events if ph == "start"}
    ends = {tid: ts for (ts, tid, ph, _) in events if ph == "end"}

    # 合法依赖保留 → t2 必须等 t1 结束才开始（分层）
    assert ends["t1"] < starts["t2"]
    # 没有 fake_dep 事件
    assert not any(ph == "fake_dep" for (_, _, ph, _) in events), events


# ---- i) P1 假依赖降级必须回写 plan：降级后 plan 里该 task 的 depends_on == [] ----
def test_i_fake_dep_writes_back_cleared_plan_and_exposes_fakes():
    node_map = {
        "repair": lambda s: _ok("repair", {"steps": ["ok"]}),
        "schedule": lambda s: _ok("schedule", {"plan": []}),
    }
    plan = _plan([
        Task(id="t1", scene="repair", depends_on=[], inputs={}, reason="修水管"),
        Task(id="t2", scene="schedule", depends_on=["t1"], inputs={},
             reason="采购时间取决于 t1 产出的 materials"),
    ])
    out = execute_plan(plan, {"query": "x", "slots": {}}, node_map=node_map)

    # 回写的 plan 反映降级后的真实 DAG：t2 的 depends_on 被清空
    by_id = {t["id"]: t for t in out["plan"]["tasks"]}
    assert by_id["t2"]["depends_on"] == []
    assert by_id["t1"]["depends_on"] == []
    # fake_deps 清单暴露给 merge / 评测
    assert out["fake_deps"]
    assert any(tid == "t2" for tid, _dep, _f in out["fake_deps"])


# ---- j) P1 对照：无假依赖时 fake_deps 为空，合法边原样保留 ----
def test_j_no_fake_dep_preserves_plan_edges():
    node_map = {
        "meal": lambda s: _ok("meal", {"recipes": ["番茄炒蛋"]}),
        "schedule": lambda s: _ok("schedule", {"plan": []}),
    }
    plan = _plan([
        Task(id="t1", scene="meal", depends_on=[], inputs={}, reason="做饭"),
        Task(id="t2", scene="schedule", depends_on=["t1"], inputs={},
             reason="按 t1 的 recipes 安排开饭时间"),  # recipes 在 meal 白名单内
    ])
    out = execute_plan(plan, {"query": "x", "slots": {}}, node_map=node_map)
    assert out["fake_deps"] == []
    by_id = {t["id"]: t for t in out["plan"]["tasks"]}
    assert by_id["t2"]["depends_on"] == ["t1"]   # 合法依赖边保留


# ---- k) P1 依赖理由缺字段：depends_on 非空但 reason 无字段名 → 剥离降级并行 ----
def test_k_missing_reason_field_strips_dep_to_parallel():
    node_map = {
        "pack": lambda s: _ok("pack", {"departure_date": "11-30"}),
        "schedule": lambda s: _ok("schedule", {"plan": []}),
    }
    # t2 有 depends_on 但 reason 没写出任何字段名（无 departure_date / 出发日期等）
    plan = _plan([
        Task(id="t1", scene="pack", depends_on=[], inputs={}, reason="定行李"),
        Task(id="t2", scene="schedule", depends_on=["t1"], inputs={},
             reason="排一下行程"),
    ])
    events = []
    out = execute_plan(plan, {"query": "x", "slots": {}}, node_map=node_map, events=events)

    # 回写 plan：t2 的 depends_on 被清空，降级为并行
    by_id = {t["id"]: t for t in out["plan"]["tasks"]}
    assert by_id["t2"]["depends_on"] == []
    # events 记了 fake_dep，原因是 missing_reason_field
    assert any(ph == "fake_dep" and "missing_reason_field" in info
               for (_, _, ph, info) in events), events
    # fake_deps 清单对外暴露
    assert any(f == "missing_reason_field" for _tid, _dep, f in out["fake_deps"])


# ---- l) P1 同源假依赖：schedule 声称 pack 的 departure_date → 剥离降级并行，events 记 same_source ----
def test_l_same_source_schedule_pack_departure_date_stripped():
    node_map = {
        "pack": lambda s: _ok("pack", {"departure_date": "11-30"}),
        "schedule": lambda s: _ok("schedule", {"plan": []}),
    }
    # t2 schedule 依赖 t1 pack，reason 声称要用 departure_date
    # → departure_date 是 planner 从问句解析传入 pack 的，不是 pack 运行时产出
    # → 同源假依赖，代码剥离该边、降级并行，事件记 same_source
    plan = _plan([
        Task(id="t1", scene="pack", depends_on=[], inputs={}, reason="定行李"),
        Task(id="t2", scene="schedule", depends_on=["t1"], inputs={},
             reason="行程以 t1 确定的 departure_date 为时间基准"),
    ])
    events = []
    out = execute_plan(plan, {"query": "x", "slots": {}}, node_map=node_map, events=events)

    by_id = {t["id"]: t for t in out["plan"]["tasks"]}
    assert by_id["t2"]["depends_on"] == []           # 同源边被清空，降级并行
    # events 记了 fake_dep，原因含 same_source
    assert any(ph == "fake_dep" and "same_source" in info
               for (_, _, ph, info) in events), events
    # fake_deps 清单对外暴露，带 same_source 前缀
    assert any("same_source" in label for _tid, _dep, label in out["fake_deps"]), out["fake_deps"]


# ---- m) P1 同源对照：schedule 声称 pack 的 weather（运行时真实产出）→ 不剥离 ----
def test_m_same_source_weather_dep_kept():
    node_map = {
        "pack": lambda s: _ok("pack", {"weather": "有雨"}),
        "schedule": lambda s: _ok("schedule", {"plan": []}),
    }
    # reason 声称 pack 的 weather —— weather 不在同源字段集，是 pack 运行时真实产出 → 保留
    plan = _plan([
        Task(id="t1", scene="pack", depends_on=[], inputs={}, reason="定行李"),
        Task(id="t2", scene="schedule", depends_on=["t1"], inputs={},
             reason="行程提醒参考 t1 产出的 weather"),
    ])
    out = execute_plan(plan, {"query": "x", "slots": {}}, node_map=node_map)
    by_id = {t["id"]: t for t in out["plan"]["tasks"]}
    assert by_id["t2"]["depends_on"] == ["t1"]        # 合法依赖边保留
    assert not any("same_source" in label for _t, _d, label in out["fake_deps"])


# ---- n) 全局超时：预算已用完时不再启动任务，直接 skipped ----
def test_n_global_deadline_skips_tasks():
    called = []
    plan = _plan([Task(id="t1", scene="pack", depends_on=[], inputs={}, reason="定行李")])
    out = execute_plan(
        plan, {"query": "x", "slots": {}},
        node_map={"pack": lambda s: called.append(1) or _ok("pack", {})},
        deadline_s=-1,          # 预算立即耗尽
    )
    assert not called, "超时后不得再执行任务"
    row = out["task_results"][0]
    assert row["status"] == "skipped"
    assert row["reason"] == "全局超时"
