"""装配图：planner → executor → merge。

planner 把一句话拆成带依赖的任务 DAG；executor 按依赖分层调度、跨任务传递上游产物；
merge 用固定模板合成最终答案。三个节点线性串联，executor 内部自行处理并发与依赖，
不借助 Send / 条件边表达分层。
"""
from langgraph.graph import END, START, StateGraph

from app.graph.executor import executor_node
from app.graph.nodes import merge
from app.graph.planner import plan_node
from app.graph.state import JuxuState


def build_graph():
    g = StateGraph(JuxuState)

    g.add_node("planner", plan_node)
    g.add_node("executor", executor_node)
    g.add_node("merge", merge.merge_node)

    g.add_edge(START, "planner")
    g.add_edge("planner", "executor")
    g.add_edge("executor", "merge")
    g.add_edge("merge", END)

    return g.compile()


agent = build_graph()
