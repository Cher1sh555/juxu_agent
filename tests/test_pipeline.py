"""端到端联通性测试：用假模型替掉 LLM，验证「规划 → 并发执行 → 合并」整条链路真的跑得通。

不消耗 API 额度，也不依赖 .env 里的 key，适合每次改图之后先跑它。
"""
from app.graph import builder
from app.graph.nodes import _common
from app.schemas.router import RouteDecision, Slots
from app.schemas.scenes import MealPlan, PackPlan

FAKE_ROUTE = RouteDecision(
    intents=["meal", "pack"],
    slots=Slots(ingredients=["鸡蛋", "牛奶"], days=3, destination="西安", trip_type="旅游"),
)

FAKE_DATA = {
    "meal": MealPlan(recipes=[], shopping_list=["葱"], expire_priority=["牛奶"], note=""),
    "pack": PackPlan(
        items=[{"category": "证件", "items": ["身份证"]}],
        reminders=["充电器"],
        weather_note="多雨",
    ),
}


class _FakeStructured:
    """适配 get_structured_llm(schema, temperature) 返回值：直接有 invoke(messages)。"""

    def __init__(self, schema):
        self.schema = schema

    def invoke(self, messages):
        if self.schema is RouteDecision:
            return FAKE_ROUTE
        scene_key = "meal" if self.schema is MealPlan else "pack"
        return FAKE_DATA[scene_key]


def _fake_get_structured_llm(schema, temperature=0.0):
    return _FakeStructured(schema)


FAKE_PLAN = {
    "user_goal": "去西安玩并清空冰箱",
    "tasks": [
        {"id": "t1", "scene": "meal", "depends_on": [], "inputs": {}, "reason": ""},
        {"id": "t2", "scene": "pack", "depends_on": [], "inputs": {}, "reason": ""},
    ],
}


def fake_plan_node(state):
    return {"plan": FAKE_PLAN}


def test_end_to_end_pipeline(monkeypatch):
    # 关键：必须重新 build_graph()。模块级的 agent 在 import 时已把节点函数编译进图，
    # 事后打补丁对已编译的图无效，会真的去调 API。
    monkeypatch.setattr(builder, "plan_node", fake_plan_node)
    monkeypatch.setattr(_common, "get_structured_llm", _fake_get_structured_llm)
    graph = builder.build_graph()

    result = graph.invoke({"query": "去西安玩3天，冰箱有鸡蛋牛奶", "messages": []})

    assert len(result["task_results"]) == 2          # 两个插件确实都跑了
    assert "已同时处理 2 件事" in result["final_answer"]
    assert "身份证" in result["final_answer"]


def test_prompt_with_braces_does_not_crash():
    """router.md 的 few-shot 里有 {ingredients:...}，走模板解析会 KeyError。"""
    from app.graph.router import build_router_messages
    from app.graph.nodes._common import build_scene_messages

    msgs = build_router_messages("测试一句话")
    assert len(msgs) == 2 and "可路由场景" in msgs[0].content

    scene_msgs = build_scene_messages("meal", {"ingredients": ["鸡蛋"]}, rag_query="食材保鲜", schema=None)
    assert len(scene_msgs) == 2
    assert "参考常识" in scene_msgs[1].content
