"""同一会话内的「上一轮计划继承」：注入块、plan_patch_ok 校验、无会话零影响。

全部离线（monkeypatch get_structured_llm），不消耗 API。
"""
from app.graph import planner
from app.schemas.plan import Task, TaskPlan


def _empty_ctx(query: str) -> dict:
    return {"profile": {}, "facts": [], "note": ""}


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


class _CountingInvoker:
    """invoke 直接返回预设 plan，同时统计调用次数（用于断言无会话不多调 LLM）。"""

    def __init__(self, plan: TaskPlan, counter: dict):
        self._plan = plan
        self._counter = counter

    def invoke(self, messages):
        self._counter["n"] += 1
        return self._plan


def _patch_llm(monkeypatch, plan: TaskPlan) -> dict:
    counter = {"n": 0}

    def _get(schema, temperature=0.0):
        return _CountingInvoker(plan, counter)

    monkeypatch.setattr(planner, "get_structured_llm", _get)
    monkeypatch.setattr(planner, "load_context", _empty_ctx)
    return counter


# ---------- 1) 无会话：不注入【上一轮计划】，plan_node 输出与改动前一致、且只调一次 LLM ----------
def test_no_session_no_prev_plan_block_and_single_llm_call(monkeypatch):
    plan = _single_plan()
    counter = _patch_llm(monkeypatch, plan)

    # planner.md 提示词本身含「【上一轮计划】」与 t1 示例，不能用它们判断是否注入；
    # 注入块恒追加在 SystemMessage 末尾，故「末行是否为任务行」才是可靠判据。
    msgs = planner.build_planner_messages("随便一句话")
    last_line = msgs[0].content.rstrip().splitlines()[-1]
    assert not last_line.startswith("t1 ")
    assert "reason=" not in last_line

    out = planner.plan_node({"query": "冰箱有鸡蛋米饭，俩人吃"})
    assert out["plan"] == plan.model_dump()   # 输出与旧行为完全一致
    assert counter["n"] == 1                  # 无会话绝不多调一次 LLM


# ---------- 2) 有会话：注入块出现，且含上一轮 t1 的 destination ----------
def test_prev_plan_block_injected_with_destination(monkeypatch):
    monkeypatch.setattr(planner, "load_context", _empty_ctx)
    prev = {
        "tasks": [
            {
                "id": "t1",
                "scene": "pack",
                "depends_on": [],
                "inputs": {"destination": "杭州", "departure_date": "2026-11-30"},
                "reason": "出发日期由用户给出",
            }
        ],
        "user_goal": "去杭州出差",
    }
    msgs = planner.build_planner_messages("那改成周二呢", prev)
    content = msgs[0].content
    # 断言注入块独有的任务行格式（提示词里的示例不含 "inputs={" 这段 json）
    assert 't1 pack inputs={"destination": "杭州", "departure_date": "2026-11-30"}' in content
    assert "reason=出发日期由用户给出" in content


# ---------- 3) plan_patch_ok：未提及任务改期 → 违规；query 含「周二」→ 合规 ----------
def test_plan_patch_ok_detects_unmentioned_change_and_allows_date_tweak():
    prev = {
        "tasks": [
            {
                "id": "t1",
                "scene": "pack",
                "depends_on": [],
                "inputs": {"destination": "杭州", "departure_date": "2026-11-30"},
                "reason": "出发日期由用户给出",
            }
        ],
        "user_goal": "去杭州出差",
    }
    changed = {
        "tasks": [
            {
                "id": "t1",
                "scene": "pack",
                "depends_on": [],
                "inputs": {"destination": "杭州", "departure_date": "2026-12-02"},
                "reason": "出发日期由用户给出",
            }
        ],
        "user_goal": "去杭州出差",
    }

    # 未提及该任务却改了 departure_date → 非空违规列表，且描述指向 departure_date
    errors = planner.plan_patch_ok(prev, changed, "顺便帮我加个购物清单")
    assert errors
    assert any("departure_date" in e for e in errors)

    # query 含「周二」→ 视为提到该任务的日期，允许改期 → 合规
    assert planner.plan_patch_ok(prev, changed, "那改成周二呢") == []
