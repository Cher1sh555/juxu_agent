"""构造出的 SystemMessage 必须含 JSON 标记和 schema 里的字段名。

防止以后又把 with_structured_output 改回走 json_schema response_format 撞 400。
"""
import pytest

from app.graph.nodes._common import build_scene_messages
from app.graph.planner import build_planner_messages
from app.graph.router import build_router_messages
from app.schemas.router import RouteDecision
from app.schemas.scenes import MealPlan, PackPlan
from app.schemas.plan import TaskPlan


def _assert_system_has_hint(messages, *keywords):
    sys_content = messages[0].content
    assert "JSON" in sys_content
    assert "严格遵守" in sys_content
    for kw in keywords:
        assert kw in sys_content, f"SystemMessage 里应含 {kw!r}"


def test_router_system_has_json_and_schema_fields():
    msgs = build_router_messages("我要出门")
    _assert_system_has_hint(msgs, "intents", "slots")


def test_planner_system_has_json_and_schema_fields():
    msgs = build_planner_messages("我要出门")
    _assert_system_has_hint(msgs, "tasks", "user_goal")


def test_meal_scene_system_has_json_and_schema_fields():
    msgs = build_scene_messages("meal", {"ingredients": ["鸡蛋"]}, rag_query=None, schema=MealPlan)
    _assert_system_has_hint(msgs, "recipes", "shopping_list", "expire_priority")


def test_pack_scene_system_has_json_and_schema_fields():
    msgs = build_scene_messages("pack", {"destination": "西安"}, rag_query=None, schema=PackPlan)
    _assert_system_has_hint(msgs, "items", "reminders")


def test_scene_without_schema_omits_hint():
    """schema=None 时只放场景 prompt，不强行追加 schema_hint。"""
    msgs = build_scene_messages("meal", {"ingredients": ["鸡蛋"]}, rag_query=None, schema=None)
    sys_content = msgs[0].content
    # 含场景 prompt 本身的关键词，但不含 JSON 强约束段
    assert "菜谱" in sys_content
    assert "JSON" not in sys_content
    assert "严格遵守" not in sys_content


# ---------- run_scene_llm 重试：仅 None / 解析失败时重试，最多 3 次 ----------
class _SeqLLM:
    """顺序返回预设响应的假模型，记录调用次数；元素为 Exception 则抛出。"""

    def __init__(self, returns):
        self._returns = list(returns)
        self.calls = 0

    def invoke(self, msgs):
        self.calls += 1
        val = self._returns.pop(0)
        if isinstance(val, BaseException):
            raise val
        return val


def test_run_scene_llm_retries_once_then_succeeds():
    from app.graph.nodes._common import run_scene_llm

    fake = _SeqLLM([None, "ok-obj"])
    out = run_scene_llm("meal", None, {"ingredients": []}, rag_query=None, llm=fake)
    assert out == "ok-obj"
    assert fake.calls == 2                     # 第 1 次 None → 重试，第 2 次成功


def test_run_scene_llm_all_none_raises_scene_parse_error():
    from app.graph.nodes._common import SceneParseError, run_scene_llm

    fake = _SeqLLM([None, None, None])
    with pytest.raises(SceneParseError) as exc:
        run_scene_llm("meal", None, {"ingredients": []}, rag_query=None, llm=fake)
    assert exc.value.attempts == 3
    assert exc.value.scene == "meal"
    assert fake.calls == 3                     # 耗尽 3 次仍失败


def test_run_scene_llm_retries_on_output_parser_exception():
    from langchain_core.exceptions import OutputParserException
    from app.graph.nodes._common import run_scene_llm

    fake = _SeqLLM([OutputParserException("bad json"), "ok-obj"])
    out = run_scene_llm("meal", None, {"ingredients": []}, rag_query=None, llm=fake)
    assert out == "ok-obj"
    assert fake.calls == 2                     # 解析失败 → 重试，第 2 次成功
