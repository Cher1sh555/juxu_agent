"""记忆写入节点：merge 之后、END 之前，把本轮对话抽成长期记忆。

设计铁律：记忆失败绝不能拖垮主链路。本节点对 state 只读、返回 {}（不改任何 channel），
所有异常内部吞掉并写 warning 日志；即使 extract_and_write 内部已兜底，这里再包一层，
确保节点自身绝不抛错中断图执行。
"""
# 注意：本节点已从图中摘除（merge 直接连 END），改由 API 层在响应后后台触发；
# 文件与函数保留，供测试直接调用及未来复用。
import logging

from app.graph.state import JuxuState
from app.memory.writer import extract_and_write

logger = logging.getLogger("juxu.memory")


def memory_writer_node(state: JuxuState) -> dict:
    """读完 state 的 query / final_answer，抽取并写记忆；返回空 dict，不改动 state。"""
    try:
        query = state.get("query") or ""
        final_answer = state.get("final_answer") or ""
        results = state.get("task_results") or []
        scenes = sorted({r.get("scene") for r in results if isinstance(r, dict) and r.get("scene")})
        extract_and_write(query, final_answer, scenes)
    except Exception as e:  # noqa: BLE001 —— 记忆节点绝不抛错，主链路必须走完到 END
        logger.warning("[memory] writer node failed: %s", e)
    return {}
