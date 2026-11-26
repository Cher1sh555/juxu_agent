"""插件1：食材 → 菜谱 + 采购清单 + 易变质优先消耗。"""
from app.graph.nodes._common import collect_upstream, pack_result, run_scene_llm
from app.graph.state import JuxuState
from app.schemas.scenes import MealPlan


def meal_node(state: JuxuState) -> dict:
    slots = state.get("slots") or {}
    need = {
        "existing_ingredients": slots.get("ingredients", []),
        "allergy": slots.get("allergy", []),
        "people": slots.get("people") or 2,
        "days": slots.get("days") or 3,
        "raw_query": state["query"],
    }
    need["upstream"] = collect_upstream(state)  # 上游任务产物按 task id 注入
    plan: MealPlan = run_scene_llm(
        scene="meal",
        schema=MealPlan,
        need=need,
        rag_query="食材保鲜 易变质 搭配 储存",
        temperature=0.3,
        events=state.get("events"),
        task_id=state.get("task_id"),
    )
    return pack_result("meal", plan)
