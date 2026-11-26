"""全局状态。intents 是列表、task_results 用 add 归并，这两点是并行多任务的根基。"""
import operator
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class JuxuState(TypedDict, total=False):
    messages: Annotated[list[BaseMessage], add_messages]
    query: str                                  # 用户原始输入
    intents: list[str]                          # 路由产出，可多个
    slots: dict                                 # 抽取到的入参
    plan: dict                                  # planner 产出的任务 DAG（tasks + user_goal）
    task_outputs: dict                          # executor 产出，按 task id 索引成功结果 {id: {scene, data}}
    failed: list                                # executor 产出，失败/跳过的任务 [{task_id, scene, reason}]
    fake_deps: list                             # executor 检出并剥离的假依赖 [(task_id, dep, field), ...]
    task_results: Annotated[list[dict], operator.add]   # 各场景结果汇聚（含 success/failed/skipped）
    stats: dict                                 # executor 产出，{task_id: {attempts, seconds}}，merge 不展示
    final_answer: str
