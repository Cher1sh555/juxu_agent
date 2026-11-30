"""Planner 离线测试：用假模型验证 TaskPlan 输出是合法 DAG，不消耗 API、不依赖 .env。

覆盖：单任务无依赖、三任务链式依赖、validate_dag 对坏 DAG（环/悬空/自依赖/重复 id）
的检出、tasks 数量校验、plan_node 的重试与抛错、以及 state 契约（只返回 "plan" 一个 key）。
"""
import pytest

from app.graph import planner
from app.schemas.plan import Task, TaskPlan, validate_dag


def _single_plan() -> TaskPlan:
    return TaskPlan(
        user_goal="用现有食材做两人份的饭",
        tasks=[
            Task(
                id="t1",
                scene="meal",
                depends_on=[],
                inputs={"ingredients": ["米饭", "鸡蛋"], "people": 2},
                reason="单任务，无依赖",
            )
        ],
    )


def _chain_plan() -> TaskPlan:
    return TaskPlan(
        user_goal="出行前清空冰箱并设提醒",
        tasks=[
            Task(
                id="t1",
                scene="pack",
                depends_on=[],
                inputs={"destination": "西安", "days": 3, "departure_date": "后天"},
                reason="确定出发日期，作为时间基准",
            ),
            Task(
                id="t2",
                scene="meal",
                depends_on=["t1"],
                inputs={"ingredients": ["青菜", "鸡蛋"], "eat_before_date": "取 t1 的出发日期"},
                reason="出发前清空冰箱，截止日依赖出发日期",
            ),
            Task(
                id="t3",
                scene="schedule",
                depends_on=["t2"],
                inputs={"remind_at": "取 t2 清空完成时间"},
                reason="在清空之后安排提醒",
            ),
        ],
    )


class _PlanInvoker:
    """适配器：invoke(messages) 直接返回预设的 plan。"""

    def __init__(self, plan: TaskPlan):
        self._plan = plan

    def invoke(self, messages):
        return self._plan


class _FakeGetStructuredLLM:
    """等价于 get_structured_llm(schema, temperature) 的签名，返回固定 plan 的 invoker。"""

    def __init__(self, plan: TaskPlan):
        self._plan = plan

    def __call__(self, schema, temperature=0.0):
        return _PlanInvoker(self._plan)


class _SequenceGetStructuredLLM:
    """按顺序返回多份 plan，用于模拟「第一次坏、第二次好」的重试场景；
    同时记录每次 invoke 收到的 messages，便于断言回灌内容。"""

    def __init__(self, plans):
        self._plans = list(plans)
        self._i = 0
        self.calls: list = []

    def __call__(self, schema, temperature=0.0):
        return self

    def invoke(self, messages):
        self.calls.append(messages)
        idx = min(self._i, len(self._plans) - 1)
        self._i += 1
        return self._plans[idx]


def _bad_plan_dangling() -> TaskPlan:
    return TaskPlan(
        user_goal="x",
        tasks=[Task(id="t1", scene="meal", depends_on=["t99"], inputs={}, reason="")],
    )


# ---------- 合法 DAG：单任务无依赖 ----------
def test_single_task_no_dependency(monkeypatch):
    monkeypatch.setattr(planner, "get_structured_llm", _FakeGetStructuredLLM(_single_plan()))
    out = planner.plan_node({"query": "冰箱有鸡蛋米饭，俩人吃"})

    plan = TaskPlan.model_validate(out["plan"])
    assert validate_dag(plan) == []          # 合法 DAG，无任何违规
    assert len(plan.tasks) == 1
    assert plan.tasks[0].depends_on == []    # 单任务无依赖
    assert plan.user_goal


# ---------- 合法 DAG：三任务链式依赖 ----------
def test_three_task_chain_dependency(monkeypatch):
    monkeypatch.setattr(planner, "get_structured_llm", _FakeGetStructuredLLM(_chain_plan()))
    out = planner.plan_node({"query": "后天去西安，出门前清空冰箱再设提醒"})

    plan = TaskPlan.model_validate(out["plan"])
    assert validate_dag(plan) == []          # 链式依赖仍是合法 DAG（无环）
    assert len(plan.tasks) == 3
    # 精确集合断言：depends_on 必须一字不差
    deps = {t.id: set(t.depends_on) for t in plan.tasks}
    assert deps == {"t1": set(), "t2": {"t1"}, "t3": {"t2"}}
    # 注意：真正的拓扑执行顺序留给 B 的 executor 测，这里不做顺序断言。


# ---------- P0-2：state 契约 —— 返回值只能有 "plan" 一个 key ----------
def test_plan_node_returns_only_plan_key(monkeypatch):
    monkeypatch.setattr(planner, "get_structured_llm", _FakeGetStructuredLLM(_single_plan()))
    out = planner.plan_node({"query": "随便一句话"})
    assert set(out.keys()) == {"plan"}


# ---------- P0-1：首次坏 → 回灌重试 → 第二次好 ----------
def test_plan_node_retries_on_invalid_then_succeeds(monkeypatch):
    spy = _SequenceGetStructuredLLM([_bad_plan_dangling(), _single_plan()])
    monkeypatch.setattr(planner, "get_structured_llm", spy)

    out = planner.plan_node({"query": "x"})

    # 最终拿到的是第二次（合法）的结果
    plan = TaskPlan.model_validate(out["plan"])
    assert validate_dag(plan) == []
    # 确实调了两次，且第二次 messages 里带有回灌的错误反馈
    assert len(spy.calls) == 2
    second_contents = [getattr(m, "content", "") for m in spy.calls[1]]
    assert any("上一次输出存在以下问题" in c for c in second_contents)
    assert any("不存在" in c for c in second_contents)   # 悬空引用违规项被回灌


# ---------- P0-3：两次都坏 → 不抛异常，降级为空计划（绝不崩图 / 绝不 500） ----------
def test_plan_node_degrades_to_empty_after_retry_still_invalid(monkeypatch, caplog):
    monkeypatch.setattr(planner, "get_structured_llm", _SequenceGetStructuredLLM([_bad_plan_dangling()] * 2))
    import logging
    with caplog.at_level(logging.WARNING, logger="juxu.planner"):
        out = planner.plan_node({"query": "x"})
    # 不抛异常；降级为空计划（tasks 为空），由 merge 给兜底话术
    assert out["plan"]["tasks"] == []
    assert any("降级为空计划" in rec.getMessage() for rec in caplog.records)


# ---------- P3：tasks 数量越界（0 个或 >5 个）必须被检出 ----------
def test_task_count_out_of_range_is_rejected():
    zero = TaskPlan(user_goal="x", tasks=[])
    assert any("1~5" in e for e in validate_dag(zero))

    six = TaskPlan(
        user_goal="x",
        tasks=[Task(id=f"t{i}", scene="meal", depends_on=[], inputs={}, reason="") for i in range(1, 7)],
    )
    assert any("1~5" in e for e in validate_dag(six))


# ---------- validate_dag 对坏结构的兜底检出 ----------
def test_invalid_dag_is_detected():
    cycle = TaskPlan(
        user_goal="x",
        tasks=[
            Task(id="t1", scene="meal", depends_on=["t2"], inputs={}, reason=""),
            Task(id="t2", scene="pack", depends_on=["t1"], inputs={}, reason=""),
        ],
    )
    assert any("环" in e for e in validate_dag(cycle))

    assert any("不存在" in e for e in validate_dag(_bad_plan_dangling()))

    self_dep = TaskPlan(
        user_goal="x",
        tasks=[Task(id="t1", scene="meal", depends_on=["t1"], inputs={}, reason="")],
    )
    assert any("自依赖" in e for e in validate_dag(self_dep))

    dup = TaskPlan(
        user_goal="x",
        tasks=[
            Task(id="t1", scene="meal", depends_on=[], inputs={}, reason=""),
            Task(id="t1", scene="pack", depends_on=[], inputs={}, reason=""),
        ],
    )
    assert any("重复" in e for e in validate_dag(dup))


# ---------- 日期锚点注入：planner 与所有场景的 SystemMessage 都必须带 today_line ----------
def test_today_line_injected_into_all_system_messages():
    from app.graph.nodes._common import build_scene_messages
    from app.graph.planner import build_planner_messages
    from app.timectx import today_line

    line = today_line()
    assert line.startswith("今天：") and "Asia/Shanghai" in line

    pmsgs = build_planner_messages("下周一去杭州")
    assert line in pmsgs[0].content                          # planner SystemMessage 末尾

    # 场景节点：即便 schema=None（不追加 schema_hint）也不能省略日期锚点
    smsgs = build_scene_messages("schedule", {"busy_slots": ["x"]}, rag_query=None, schema=None)
    assert line in smsgs[0].content


# ---------- 日期对照表注入：planner 与所有场景的 SystemMessage 都必须带 calendar_block ----------
def test_calendar_block_injected_into_all_system_messages():
    from app.graph.nodes._common import build_scene_messages
    from app.graph.planner import build_planner_messages
    from app.timectx import calendar_block, calendar_table, today_date

    block = calendar_block()
    assert "日期对照表" in block and "照抄" in block
    assert calendar_table().splitlines()[0].startswith(f"{today_date():%m-%d} ")

    pmsgs = build_planner_messages("下周一去杭州")
    assert block in pmsgs[0].content

    smsgs = build_scene_messages("schedule", {"busy_slots": ["x"]}, rag_query=None, schema=None)
    assert block in smsgs[0].content


# ---------- 用例 B：出发日期来自用户问句，pack 与 schedule 必须并行（真 API，无 key 跳过） ----------
def _has_llm_key() -> bool:
    try:
        from app.config import settings
        return bool(getattr(settings, "llm_api_key", None))
    except Exception:
        return False


@pytest.mark.skipif(not _has_llm_key(), reason="无 LLM_API_KEY，跳过真实模型调用")
def test_case_b_pack_and_schedule_are_parallel():
    from app.graph.planner import plan_node

    out = plan_node({
        "query": "这周三下午交作业，晚上社团会，周四早八考试，另外下周一要去杭州出差，帮我排一下并准备行李"
    })
    tasks = out["plan"]["tasks"]
    assert len(tasks) == 2
    assert all(t["depends_on"] == [] for t in tasks), [t["depends_on"] for t in tasks]


@pytest.mark.skipif(not _has_llm_key(), reason="无 LLM_API_KEY，跳过真实模型调用")
def test_time_constraint_triggers_meal_and_schedule_parallel():
    # P1 planner：时间约束（七点前）作用于「做饭」→ 必须同时产出 meal + schedule，并行无依赖
    from app.graph.planner import plan_node

    out = plan_node({"query": "晚上七点前做完饭，帮我安排"})
    scenes = {t["scene"] for t in out["plan"]["tasks"]}
    assert {"meal", "schedule"}.issubset(scenes), scenes
    by_scene = {t["scene"]: t for t in out["plan"]["tasks"]}
    # 时间基准来自用户问句已给的截止时间，不是场景产出字段 → 不许连边
    assert by_scene["meal"]["depends_on"] == []
    assert by_scene["schedule"]["depends_on"] == []
