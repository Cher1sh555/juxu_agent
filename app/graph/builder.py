"""装配图：planner → (ask | executor) → merge → END。

planner 把一句话拆成带依赖的任务 DAG；若缺关键信息（blocking missing）且不是补充轮，
先经 ask 暂停追问一句；否则进 executor 按依赖分层调度。merge 用固定模板合成最终答案。
记忆抽取已从图中摘除，改由 API 层在响应后后台触发（见 app/api/chat.py），
避免用户白等一次结构化 LLM 调用。
"""
from langgraph.graph import END, START, StateGraph

from app.graph.executor import executor_node
from app.graph.nodes import ask, merge
from app.graph.planner import plan_node
from app.graph.state import JuxuState


def _doc_gap_does_not_block_others(plan: dict) -> bool:
    """blocking 只来自 doc（缺原文）且存在独立可跑任务时，不必整体暂停。

    doc 节点缺原文会自行早退成「请发原文」，不会编造内容；同层其它场景（如 pack）
    可以并行完成。若仍有未阻塞任务依赖被阻塞的 doc，则必须走 ask，不能抢跑。
    """
    tasks = plan.get("tasks") or []
    blocked = {m.get("task_id") for m in (plan.get("missing") or []) if m.get("blocking")}
    scene = {t.get("id"): t.get("scene") for t in tasks}
    if not blocked or any(scene.get(tid) != "doc" for tid in blocked):
        return False
    others = [t for t in tasks if t.get("id") not in blocked]
    if not others:
        return False
    deps = {t.get("id"): set(t.get("depends_on") or []) for t in tasks}

    def _touches_blocked(tid: str, seen: set) -> bool:
        if tid in seen:
            return False
        seen.add(tid)
        return any(d in blocked or _touches_blocked(d, seen) for d in deps.get(tid, ()))

    return not any(_touches_blocked(t.get("id"), set()) for t in others)


def route_after_plan(state: JuxuState) -> str:
    """planner 之后的路由：有 blocking 缺失且不是补充轮 → ask；否则 executor。

    例外：只有 doc 缺原文、且其它任务与它无依赖时，让 executor 照常跑独立任务，
    doc 自己会输出「请发原文」，不再用一句追问把整份计划挡住。
    """
    plan = state.get("plan") or {}
    has_blocking = any(m.get("blocking") for m in (plan.get("missing") or []))
    # 补充轮（已有 prev_plan）绝不再进 ask，否则会反复追问形成死循环
    if has_blocking and not state.get("prev_plan") and not _doc_gap_does_not_block_others(plan):
        return "ask"
    return "executor"


def build_graph():
    g = StateGraph(JuxuState)

    g.add_node("planner", plan_node)
    g.add_node("ask", ask.ask_node)
    g.add_node("executor", executor_node)
    g.add_node("merge", merge.merge_node)

    g.add_edge(START, "planner")
    g.add_conditional_edges(
        "planner", route_after_plan, {"ask": "ask", "executor": "executor"}
    )
    g.add_edge("ask", END)
    g.add_edge("executor", "merge")
    g.add_edge("merge", END)

    return g.compile()


agent = build_graph()
