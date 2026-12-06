"""全局状态。plan 是任务 DAG，task_results 用 add 归并，这两点是多任务执行的根基。"""
import operator
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class JuxuState(TypedDict, total=False):
    messages: Annotated[list[BaseMessage], add_messages]
    query: str                                  # 用户原始输入
    intents: list[str]                          # 场景列表（现由 plan 派生，可多个；router 已废弃）
    slots: dict                                 # 抽取到的入参
    plan: dict                                  # planner 产出的任务 DAG（tasks + user_goal）
    task_outputs: dict                          # executor 产出，按 task id 索引成功结果 {id: {scene, data}}
    failed: list                                # executor 产出，失败/跳过的任务 [{task_id, scene, reason}]
    fake_deps: list                             # executor 检出并剥离的假依赖 [(task_id, dep, field), ...]
    task_results: Annotated[list[dict], operator.add]   # 各场景结果汇聚（含 success/failed/skipped）
    stats: dict                                 # executor 产出，{task_id: {attempts, seconds, prompt_tokens, completion_tokens}}，merge 不展示
    usage_total: dict                           # executor 产出，{prompt_tokens, completion_tokens, total_tokens, calls}，供报表统计
    final_answer: str
    prev_plan: dict | None                      # 上一轮计划（同一 session 内继承；None=单轮/无会话，planner 行为与旧版完全一致）
    session_id: str | None                      # 会话 id，API 侧用于持久化轮次与回传前端
