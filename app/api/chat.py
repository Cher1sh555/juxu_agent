"""对话接口：一次性返回完整结构化结果，便于前端按场景分块渲染。"""
import json

from fastapi import APIRouter
from pydantic import BaseModel

from app.graph.builder import agent

router = APIRouter()


class ChatRequest(BaseModel):
    query: str


@router.post("/chat")
async def chat(req: ChatRequest):
    result = await agent.ainvoke({"query": req.query, "messages": []})
    return {
        "intents": result.get("intents", []),
        "slots": result.get("slots", {}),
        "blocks": result.get("task_results", []),
        "answer": result.get("final_answer", ""),
    }


@router.post("/chat/debug")
async def chat_debug(req: ChatRequest):
    """给答辩/录屏用：把路由结果一并吐出来，方便展示「自主路由」。"""
    result = await agent.ainvoke({"query": req.query, "messages": []})
    return json.loads(json.dumps({
        "intents": result.get("intents", []),
        "slots": result.get("slots", {}),
        "answer": result.get("final_answer", ""),
    }, ensure_ascii=False))
