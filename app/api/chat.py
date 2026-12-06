"""对话接口：一次性返回完整结构化结果，便于前端按场景分块渲染。

全局兜底：agent.invoke 任何异常都不抛给 FastAPI（绝不出现 500），
返回 200 + 兜底话术，完整堆栈写 warning 日志。
"""
import asyncio
import json
import logging
import threading
import time
import uuid

from fastapi import APIRouter, BackgroundTasks
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.graph.builder import agent
from app.graph.executor import CURRENT_ON_EVENT
from app.memory.db import count_turns, load_last_plan, save_turn
from app.memory.writer import extract_and_write

logger = logging.getLogger("juxu.api")
router = APIRouter()

_FALLBACK_ANSWER = "这次没能处理成功，可以换个说法再试一次。"


class ChatRequest(BaseModel):
    query: str
    session_id: str | None = None


def _intents_from_plan(result: dict) -> list[str]:
    """intents 从 plan 的任务 scene 派生（图中已无 router 节点），保持出现顺序去重。"""
    seen: set[str] = set()
    intents: list[str] = []
    for t in (result.get("plan") or {}).get("tasks") or []:
        scene = t.get("scene")
        if scene and scene not in seen:
            seen.add(scene)
            intents.append(scene)
    return intents


@router.post("/chat")
async def chat(req: ChatRequest, background: BackgroundTasks):
    # 会话 id：请求带则沿用，不带则生成一个新的回传前端（下一轮前端带上即可继承计划）
    session_id = req.session_id or uuid.uuid4().hex
    t_start = time.perf_counter()
    try:
        payload: dict = {"query": req.query, "messages": []}
        if req.session_id:
            # 有会话才读上一轮计划；无会话不传 prev_plan（planner 走单轮旧路径）
            prev = load_last_plan(req.session_id)
            if prev:
                payload["prev_plan"] = prev
            payload["session_id"] = req.session_id
        result = await agent.ainvoke(payload)
        agent_cost = time.perf_counter() - t_start
    except Exception:  # noqa: BLE001 —— 全局兜底，任何异常都转 200 兜底话术，禁止 500
        logger.warning("/chat agent 调用失败，返回兜底话术", exc_info=True)
        return {
            "intents": [],
            "slots": {},
            "blocks": [],
            "answer": _FALLBACK_ANSWER,
            "awaiting_input": False,
            "session_id": session_id,
        }
    # 请求成功后落库本轮（供下一轮继承）；落库失败不影响响应
    try:
        save_turn(
            session_id,
            count_turns(session_id) + 1,
            req.query,
            result.get("plan") or {},
            result.get("final_answer", ""),
        )
    except Exception:  # noqa: BLE001
        logger.warning("/chat 保存会话轮次失败（忽略）", exc_info=True)

    final_answer = result.get("final_answer", "")
    # scenes 必须在主协程里从 result 取好；后台任务只拿到纯数据，不再碰 state
    scenes = sorted({
        r.get("scene")
        for r in (result.get("task_results") or [])
        if isinstance(r, dict) and r.get("scene")
    })
    # 记忆抽取改到响应发出之后后台执行：用户不再为这次结构化 LLM 调用白等
    background.add_task(extract_and_write, req.query, final_answer, scenes)

    total_cost = time.perf_counter() - t_start
    logger.info("[perf] agent=%0.2fs total=%0.2fs", agent_cost, total_cost)
    return {
        "intents": _intents_from_plan(result),
        "slots": {},  # 字段保留给前端；多场景入参形状不一，不再从 plan 强行拼
        "blocks": result.get("task_results", []),
        "answer": final_answer,
        # ask 暂停追问时 plan.awaiting_input=True，前端据此显示「等你补充」
        "awaiting_input": bool((result.get("plan") or {}).get("awaiting_input")),
        "session_id": session_id,
    }


@router.post("/chat/debug")
async def chat_debug(req: ChatRequest):
    """给答辩/录屏用：把规划结果一并吐出来，方便展示「自主拆解」。"""
    try:
        result = await agent.ainvoke({"query": req.query, "messages": []})
    except Exception:  # noqa: BLE001 —— 同 /chat，禁止 500
        logger.warning("/chat/debug agent 调用失败，返回兜底话术", exc_info=True)
        return {"intents": [], "slots": {}, "answer": _FALLBACK_ANSWER}
    return json.loads(json.dumps({
        "intents": _intents_from_plan(result),
        "slots": {},
        "answer": result.get("final_answer", ""),
    }, ensure_ascii=False))


def _sse(event: str, payload: dict) -> str:
    """拼一帧 SSE：event 名 + 单行 JSON data + 空行结束。"""
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _extract_memory_safe(query: str, answer: str, scenes: list[str]) -> None:
    """后台线程：抽取并写入记忆；异常只记日志，绝不影响已发出的响应。"""
    try:
        extract_and_write(query, answer, scenes)
    except Exception:  # noqa: BLE001
        logger.warning("/chat/stream 记忆写入失败（忽略）", exc_info=True)


@router.get("/chat/stream")
async def chat_stream(q: str, session_id: str | None = None):
    """事件流：plan（任务图）→ task（逐条完成）→ final（正文）。

    帧格式：event: <name>\\ndata: <json>\\n\\n。异常推 event: error，绝不 500。
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    sid = session_id or uuid.uuid4().hex

    def _on_event(kind: str, payload: dict) -> None:
        # 在 executor 线程里被调用：切回事件循环线程入队，避免跨线程直接操作 asyncio 对象
        loop.call_soon_threadsafe(queue.put_nowait, (kind, payload))

    payload_in: dict = {"query": q, "messages": []}
    if session_id:
        prev = load_last_plan(session_id)
        if prev:
            payload_in["prev_plan"] = prev
        payload_in["session_id"] = session_id

    def _run_agent() -> dict:
        # 在 to_thread 的线程内设置回调通道，executor_node 读取后传给 execute_plan
        token = CURRENT_ON_EVENT.set(_on_event)
        try:
            return agent.invoke(payload_in)
        finally:
            CURRENT_ON_EVENT.reset(token)

    async def _gen():
        try:
            fut = asyncio.create_task(asyncio.to_thread(_run_agent))
            while True:
                getter = asyncio.create_task(queue.get())
                done, _ = await asyncio.wait(
                    {getter, fut}, return_when=asyncio.FIRST_COMPLETED
                )
                if getter in done:
                    kind, data = getter.result()
                    if kind == "plan":
                        yield _sse("plan", data)
                    elif kind == "task_done":
                        yield _sse("task", data)
                    # task_start 不单独推：前端只需 plan → 逐条 task_done → final
                    continue
                getter.cancel()
                break

            result = fut.result()
            # 冲掉可能还排在循环就绪队列里的最后几个事件，再补推一遍
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            while not queue.empty():
                kind, data = queue.get_nowait()
                if kind == "plan":
                    yield _sse("plan", data)
                elif kind == "task_done":
                    yield _sse("task", data)

            answer = result.get("final_answer", "")
            scenes = sorted({
                r.get("scene")
                for r in (result.get("task_results") or [])
                if isinstance(r, dict) and r.get("scene")
            })
            # final 之前同步落库本轮（毫秒级 sqlite 写），保证下一轮能继承；异常只记日志
            try:
                save_turn(sid, count_turns(sid) + 1, q, result.get("plan") or {}, answer)
            except Exception:  # noqa: BLE001
                logger.warning("/chat/stream 保存会话轮次失败（忽略）", exc_info=True)
            final_ts = time.time()
            yield _sse("final", {
                "answer": answer,
                "intents": _intents_from_plan(result),
                "session_id": sid,
            })
            logger.info("[perf] /chat/stream final-sent ts=%0.3f", final_ts)
            # 记忆抽取放后台 daemon 线程：不 await、不阻塞连接收尾（否则输入框多锁 1~3 秒）
            threading.Thread(
                target=_extract_memory_safe, args=(q, answer, scenes), daemon=True
            ).start()
            logger.info("[perf] /chat/stream closed ts=%0.3f（final 后 %.1fms）",
                        time.time(), (time.time() - final_ts) * 1000)
        except Exception as e:  # noqa: BLE001 —— 流内任何异常都推 error 帧，禁止 500
            logger.warning("/chat/stream 处理失败", exc_info=True)
            yield _sse("error", {
                "message": f"这次没能处理成功，可以换个说法再试一次（{type(e).__name__}）",
                "session_id": sid,
            })

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
