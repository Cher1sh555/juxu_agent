"""插件1：食材 → 菜谱 + 采购清单 + 易变质优先消耗。"""
from app.graph.nodes._common import collect_upstream, pack_result, run_scene_llm
from app.graph.state import JuxuState
from app.memory.reader import diet_profile, load_context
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
    # 长期画像里的忌口 / 饮食偏好（读取失败时为空 dict，不影响主链路）
    ctx = load_context(state["query"])
    need["profile"] = diet_profile((ctx or {}).get("profile") or {})
    # 与 query 相关或 source='user' 的 top5 事实（结构 [{subject,attr,value}]），
    # 供 meal.md 强制「余量食材必须做菜」；读取失败时为空列表
    need["facts"] = (ctx or {}).get("facts", [])
    need["upstream"] = collect_upstream(state)  # 上游任务产物按 task id 注入
    plan: MealPlan = run_scene_llm(
        scene="meal",
        schema=MealPlan,
        need=need,
        rag_query="食材保鲜 易变质 搭配 储存",
        temperature=0.3,
        events=state.get("events"),
        task_id=state.get("task_id"),
        deadline_ts=state.get("deadline_ts"),
    )
    return pack_result("meal", plan)
