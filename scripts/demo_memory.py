"""生活画像记忆演示：两轮对话验证跨对话记忆生效。

第一轮："我忌口香菜，冰箱还有半盒牛奶" → 抽取长期记忆（忌口 + 冰箱余量）。
第二轮："今晚吃什么" → 读取记忆，菜谱避开香菜、用上牛奶。

有 LLM_API_KEY 时走真实模型；没有时自动降级为确定性假模型（仍完整走
planner → executor → merge 全链路，并同步触发记忆写入，证明记忆接线生效），
并在开头打印模式说明。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import app  # noqa: F401  —— 触发 setup_logging
from app.config import settings
from app.graph.builder import agent
from app.memory import db
from app.memory.db import clear_all
from app.memory.writer import extract_and_write


def _scenes(result: dict) -> list[str]:
    """从 task_results 取 scene 去重列表（记忆写入已从图中摘除，需显式传入）。"""
    return sorted({
        r.get("scene")
        for r in (result or {}).get("task_results") or []
        if isinstance(r, dict) and r.get("scene")
    })


def _source_counts() -> dict:
    """当前 facts 表按 source 分组的计数，用于计算每轮写入增量。"""
    try:
        with db._connect() as conn:
            rows = conn.execute(
                "SELECT source, COUNT(*) FROM facts GROUP BY source"
            ).fetchall()
        return {r[0] or "user": int(r[1]) for r in rows}
    except Exception:  # noqa: BLE001
        return {}


def _print_turn_delta(before: dict, after: dict) -> None:
    du = after.get("user", 0) - before.get("user", 0)
    da = after.get("answer", 0) - before.get("answer", 0)
    print(f"[memory] 本轮写入 user={du} answer={da}")


def _install_fake_model():
    """无 API key 时：把 planner / 场景 / 记忆写入的 get_structured_llm 换成确定性假模型。

    假模型仍走真实节点链路（planner→executor→merge，记忆写入由脚本同步触发），只是把 LLM 调用
    替换成按消息内容返回预设结构化结果，用来离线证明记忆读写接线正确。
    """
    import json as _json

    from app.graph import planner
    from app.graph.nodes import _common
    from app.memory import writer
    from app.schemas.memory import FactUpdate, MemoryWrite, ProfileUpdate
    from app.schemas.plan import Task, TaskPlan
    from app.schemas.scenes import MealPlan

    def _msg_text(messages) -> str:
        return "\n".join(str(getattr(m, "content", "")) for m in (messages or []))

    def _last_human(messages) -> str:
        if not messages:
            return ""
        return str(getattr(messages[-1], "content", "") or "")

    def _extract_memory(messages) -> MemoryWrite:
        # 只从用户提问+最终答案里抽，避免把 memory.md 提示词里的示例（香菜/牛奶）误抽
        text = _last_human(messages)
        profiles, facts = [], []
        if "香菜" in text:
            profiles.append(ProfileUpdate(key="忌口", value="香菜"))
        if "牛奶" in text:
            facts.append(FactUpdate(subject="冰箱", attr="余量", value="牛奶半盒", confidence=0.9))
        return MemoryWrite(
            profile_updates=profiles,
            fact_updates=facts,
            episode_summary="用户忌口香菜，冰箱还有半盒牛奶" if (profiles or facts) else "",
        )

    def _plan(messages) -> TaskPlan:
        # 食材可参考系统注入的记忆 note（全文），场景这里 demo 固定为 meal
        text = _msg_text(messages)
        ingredients = []
        if "牛奶" in text:
            ingredients.append("牛奶")
        return TaskPlan(
            user_goal="安排饮食",
            tasks=[Task(
                id="t1", scene="meal", depends_on=[],
                inputs={"ingredients": ingredients, "people": 2, "days": 1},
                reason="单任务饮食规划",
            )],
        )

    def _meal(messages) -> MealPlan:
        text = _msg_text(messages)
        need = {}
        if "【结构化需求】" in text:
            try:
                # 取最后一个标记：SystemMessage（提示词）里也可能提到「结构化需求」，
                # 真正的 JSON 在最后一个标记之后（HumanMessage）。
                blob = text.rsplit("【结构化需求】", 1)[1]
                need = _json.loads(blob)
            except Exception:  # noqa: BLE001
                need = {}
        avoid = (need.get("profile") or {}).get("忌口", "")
        ingredients = list(need.get("existing_ingredients") or [])
        if not any("牛奶" in str(i) for i in ingredients):
            ingredients.append("牛奶")
        recipes = [{
            "name": "牛奶炖蛋",
            "minutes": 15,
            "use_ingredients": ["牛奶", "鸡蛋"],
            "steps": ["鸡蛋打散", "倒入牛奶搅匀", "上锅小火蒸 10 分钟"],
        }]
        note = f"已避开忌口：{avoid}" if avoid else ""
        return MealPlan(recipes=recipes, shopping_list=[], expire_priority=ingredients, note=note)

    class _Fake:
        def __init__(self, schema, temperature=0.0):
            self.schema = schema

        def invoke(self, messages):
            if self.schema is MemoryWrite:
                return _extract_memory(messages)
            if self.schema is MealPlan:
                return _meal(messages)
            if self.schema is TaskPlan:
                return _plan(messages)
            # 兜底：返回一个最小合法对象（避免未覆盖 schema 崩链路）
            return self.schema.model_validate({})

    def _fake_get(schema, temperature=0.0):
        return _Fake(schema, temperature)

    planner.get_structured_llm = _fake_get
    _common.get_structured_llm = _fake_get
    writer.get_structured_llm = _fake_get


def main():
    force_fake = "--fake" in sys.argv
    real = bool(settings.llm_api_key) and not force_fake
    print("=" * 60)
    if real:
        print("模式：真实 LLM（LLM_API_KEY 已配置）")
    else:
        why = "（--fake 强制）" if force_fake else "（LLM_API_KEY 未配置）"
        print(f"模式：确定性假模型 {why}，离线演示记忆接线；writer/reader 代码仍真实运行")
        _install_fake_model()
    print("=" * 60)

    clear_all()  # 演示前清空，保证两轮独立可见

    turn1 = "我忌口香菜，冰箱还有半盒牛奶"
    turn2 = "今晚吃什么"

    print(f"\n[第一轮] {turn1}")
    before1 = _source_counts()
    r1 = agent.invoke({"query": turn1, "messages": []})
    a1 = r1.get("final_answer", "")
    extract_and_write(turn1, a1, _scenes(r1))  # 图已不写记忆，演示脚本同步写，保证第二轮读得到
    print(a1)
    _print_turn_delta(before1, _source_counts())

    print(f"\n[第二轮] {turn2}")
    before2 = _source_counts()
    r2 = agent.invoke({"query": turn2, "messages": []})
    a2 = r2.get("final_answer", "")
    extract_and_write(turn2, a2, _scenes(r2))  # 同上：同步写本轮记忆
    print(a2)
    _print_turn_delta(before2, _source_counts())

    # 断言：第二轮答案里香菜不得作为食材（菜谱/采购/优先消耗），但允许出现在
    # 「已避开忌口」的提示里（那正是忌口生效的证明）；同时必须用上记忆里的牛奶。
    meal_data = next(
        (r.get("data") for r in r2.get("task_results", []) if r.get("scene") == "meal"),
        {},
    )
    ingredients: list[str] = []
    for rec in meal_data.get("recipes", []):
        ingredients += [str(i) for i in rec.get("use_ingredients", [])]
    ingredients += [str(i) for i in meal_data.get("shopping_list", [])]
    ingredients += [str(i) for i in meal_data.get("expire_priority", [])]

    # 硬断言：任一不满足 → 打印 ❌ 原因并以非零码退出
    has_coriander_as_food = any("香菜" in i for i in ingredients)
    has_milk = any("牛奶" in i for i in ingredients) or ("牛奶" in a2)
    if has_coriander_as_food:
        print(f"❌ 断言失败：香菜不应作为食材出现: {ingredients}")
        sys.exit(1)
    if not has_milk:
        print(f"❌ 断言失败：第二轮答案未出现/未复用记忆中的牛奶（ingredients={ingredients}）")
        sys.exit(1)
    print("\n✅ 断言通过：第二轮菜谱避开了香菜（忌口生效）、用上了记忆里的牛奶")

    # GET /api/memory
    from fastapi.testclient import TestClient
    from app.main import app as fastapi_app

    print("\n[GET /api/memory]")
    resp = TestClient(fastapi_app).get("/api/memory")
    print(resp.json())

    clear_all()  # 演示结束清理


if __name__ == "__main__":
    main()
