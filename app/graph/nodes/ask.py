"""ask 节点：planner 发现「缺了就无法执行」的信息时，先暂停并追问一句。

只有 plan.missing 里存在 blocking 项、且本轮不是补充轮时，才由 builder 路由到这里。
输出直接作为 final_answer（不再经过 merge）：一次只问一个问题，用户补充后下一轮继续执行。
"""
from app.graph.state import JuxuState

# scene 的中文名，用于「要排{HH}还得知道：…」
_SCENE_CN = {"meal": "饮食", "pack": "出行", "repair": "维修", "doc": "文档", "schedule": "日程"}


def ask_node(state: JuxuState) -> dict:
    """取第一条 blocking missing，构造一句问句作为 final_answer；并标记 plan 等待补充。"""
    plan = state.get("plan") or {}
    blocking = next(
        (m for m in (plan.get("missing") or []) if m.get("blocking")),
        None,
    )
    if not blocking:
        return {"final_answer": "", "task_results": []}

    task_id = blocking.get("task_id")
    scene = next(
        (t.get("scene") for t in (plan.get("tasks") or []) if t.get("id") == task_id),
        "",
    )
    hh = _SCENE_CN.get(scene, scene or "这件事")
    question = blocking.get("question") or ""
    answer = f"要排{hh}还得知道：{question}（回我一句就行）"

    # 标记等待用户补充：前端据此显示「等你补充」，下一轮据此判定为补充轮（直接进 executor）
    plan["awaiting_input"] = True
    return {"final_answer": answer, "task_results": [], "plan": plan}
