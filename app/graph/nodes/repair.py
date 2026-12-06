"""插件3：家电故障自查引导（只做排查，不做拆机指导）。"""
from app.graph.nodes._common import collect_upstream, pack_result, run_scene_llm
from app.graph.state import JuxuState
from app.schemas.scenes import RepairPlan


def repair_node(state: JuxuState) -> dict:
    slots = state.get("slots") or {}
    need = {
        "symptom": slots.get("symptom") or state["query"],
        "raw_query": state["query"],
    }
    need["upstream"] = collect_upstream(state)  # 上游任务产物按 task id 注入
    plan: RepairPlan = run_scene_llm(
        scene="repair",
        schema=RepairPlan,
        need=need,
        rag_query="家电故障 排查步骤 断网 不制冷 跳闸 安全",
        temperature=0.1,
        events=state.get("events"),
        task_id=state.get("task_id"),
        deadline_ts=state.get("deadline_ts"),
    )
    return pack_result("repair", plan)
