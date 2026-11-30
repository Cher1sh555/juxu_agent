"""对话接口：一次性返回完整结构化结果，便于前端按场景分块渲染。

全局兜底：agent.invoke 任何异常都不抛给 FastAPI（绝不出现 500），
返回 200 + 兜底话术，完整堆栈写 warning 日志。
"""
import json
import logging

from fastapi import APIRouter
from pydantic import BaseModel

from app.graph.builder import agent

logger = logging.getLogger("juxu.api")
router = APIRouter()

_FALLBACK_ANSWER = "这次没能处理成功，可以换个说法再试一次。"


class ChatRequest(BaseModel):
    query: str


@router.post("/chat")
async def chat(req: ChatRequest):
    try:
        result = await agent.ainvoke({"query": req.query, "messages": []})
    except Exception:  # noqa: BLE001 —— 全局兜底，任何异常都转 200 兜底话术，禁止 500
        logger.warning("/chat agent 调用失败，返回兜底话术", exc_info=True)
        return {
            "intents": [],
            "slots": {},
            "blocks": [],
            "answer": _FALLBACK_ANSWER,
        }
    return {
        "intents": result.get("intents", []),
        "slots": result.get("slots", {}),
        "blocks": result.get("task_results", []),
        "answer": result.get("final_answer", ""),
    }


@router.post("/chat/debug")
async def chat_debug(req: ChatRequest):
    """给答辩/录屏用：把路由结果一并吐出来，方便展示「自主路由」。"""
    try:
        result = await agent.ainvoke({"query": req.query, "messages": []})
    except Exception:  # noqa: BLE001 —— 同 /chat，禁止 500
        logger.warning("/chat/debug agent 调用失败，返回兜底话术", exc_info=True)
        return {"intents": [], "slots": {}, "answer": _FALLBACK_ANSWER}
    return json.loads(json.dumps({
        "intents": result.get("intents", []),
        "slots": result.get("slots", {}),
        "answer": result.get("final_answer", ""),
    }, ensure_ascii=False))
