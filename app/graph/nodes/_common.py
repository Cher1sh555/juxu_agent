"""场景节点的公共执行逻辑：提示词 + 场景知识库检索 + 结构化输出，五行代码一个新插件。

提示词统一用 SystemMessage 直接承载，不走模板解析：
md 里可能出现花括号（示例、JSON 片段），走 ChatPromptTemplate 会被误当变量名。
"""
import json
import time

import openai
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import HumanMessage, SystemMessage

from app.graph.nodes.query_dates import format_query_anchors, resolve_query_anchors
from app.llm import get_structured_llm, schema_hint, take_parsed, usage_of
from app.memory.reader import load_context
from app.prompt_loader import load_prompt
from app.rag.retriever import get_retriever
from app.timectx import calendar_block, today_date, today_line


class SceneParseError(Exception):
    """场景模型连续多次未能返回可解析结果（解析失败或返回 None）。"""

    def __init__(self, scene: str, attempts: int, timeout: bool = False):
        self.scene = scene
        self.attempts = attempts
        self.timeout = timeout
        if timeout:
            super().__init__(f"场景 {scene} 执行超时（全局截止时间已过）")
        else:
            super().__init__(f"场景 {scene} 连续 {attempts} 次未返回可解析结果")


RETRY_HINT = (
    "上一次没有返回可解析的 JSON。必须输出一个完整 JSON 对象，"
    "不得为空、不得省略必填字段。"
)


def build_scene_messages(scene: str, need: dict, rag_query: str | None, schema=None, extra_human: str = ""):
    """构造场景节点的 SystemMessage + HumanMessage。

    schema 为空时仅返回场景 prompt；传入时会在 SystemMessage 末尾追加 schema_hint(schema)，
    把 schema 自身注入，保证 json_mode 下模型能产出合法 JSON。
    """
    context = "（本场景暂无参考知识，请基于通用常识作答并保持谨慎）"
    if rag_query:
        docs = get_retriever(scene).invoke(rag_query)
        if docs:
            context = "\n".join(
                f"- [{d.metadata.get('source', '')}] {d.page_content}" for d in docs
            )

    need_text = json.dumps(need, ensure_ascii=False, indent=2)
    human = f"【参考常识】\n{context}\n\n【结构化需求】\n{need_text}"
    if extra_human:
        human += f"\n\n{extra_human}"
    sys_content = load_prompt(scene) + (schema_hint(schema) if schema else "")
    sys_content += "\n" + today_line()       # 任何场景都不得省略日期锚点
    sys_content += "\n" + calendar_block()   # 注入日期对照表，禁止模型自行推算
    # 注入用户原句里已算好的「事项→日期」锚点（所有场景：schedule 用 raw_query，doc 用 user_question）
    raw_query = (need.get("raw_query") or need.get("user_question")) if isinstance(need, dict) else None
    if raw_query:
        anchor_block = format_query_anchors(resolve_query_anchors(raw_query, today_date()))
        if anchor_block:
            sys_content += "\n" + anchor_block
    return [SystemMessage(content=sys_content), HumanMessage(content=human)]


def run_scene_llm(
    scene: str,
    schema,
    need: dict,
    rag_query: str | None = None,
    temperature: float = 0.2,
    llm=None,
    events: list | None = None,
    task_id: str | None = None,
    deadline_ts: float | None = None,
):
    """调用场景模型，最多尝试 3 次。

    可重试错误（与解析失败同路径）：JSON 解析失败 / 返回 None / 请求超时 / 连接中断。
    第 2 次起 temperature +0.2，并在 HumanMessage 末尾追加 RETRY_HINT。
    其它异常（鉴权、4xx 等）原样上抛，不重试。3 次仍失败抛 SceneParseError。

    llm 可注入（测试用，绕过 get_structured_llm）；events/task_id 用于把 retry
    事件写入共享事件流，供 executor 统计 attempts。
    deadline_ts：全局截止时间（time.time() 口径）；重试前已过期则直接抛超时错误，不再发请求。
    """
    retryable = (OutputParserException, openai.APITimeoutError, openai.APIConnectionError)
    # 所有场景统一注入用户画像（raw_query 来自 need；pack/meal 自己的注入保留，重复无妨）。
    # 每次调用多一次 sqlite 读（<5ms），按要求不加缓存层。
    note = ""
    if isinstance(need, dict):
        note = load_context(need.get("raw_query") or "").get("note") or ""
    for attempt in range(1, 4):
        if deadline_ts is not None and time.time() > deadline_ts:
            raise SceneParseError(scene, attempts=attempt - 1, timeout=True)
        cur_temp = temperature + 0.2 * (attempt - 1)
        cur_llm = llm if llm is not None else get_structured_llm(schema, temperature=cur_temp)
        extra = RETRY_HINT if attempt > 1 else ""
        t_call = time.time()
        try:
            messages = build_scene_messages(scene, need, rag_query, schema=schema, extra_human=extra)
            if note:
                messages[0] = SystemMessage(content=messages[0].content + "\n" + note)
            out = cur_llm.invoke(messages)
            parsed = take_parsed(out)
        except retryable:
            out, parsed = None, None
        if parsed is not None:
            # 记录本次调用的 token 用量（phase=usage，供 executor 汇总到 stats / usage_total）
            if events is not None and task_id is not None:
                prompt_tokens, completion_tokens = usage_of(out)
                # 沿用 events 的 4 元组约定：(时间, task_id, phase, 详情)
                events.append((time.time(), task_id, "usage", {
                    "scene": scene,
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "seconds": round(time.time() - t_call, 3),
                }))
            return parsed
        if events is not None and task_id is not None:
            events.append((time.time(), task_id, "retry", attempt))
    raise SceneParseError(scene, attempts=3)


def collect_upstream(state) -> dict:
    """从 state["task_outputs"] 里取本任务 depends_on 的上游产物。

    返回 {上游 task_id: {"scene":..., "data":...}}，按 task id 索引，不按 inputs 键名匹配。
    executor 会把每个任务的 depends_on 与共享的 task_outputs 注入到该任务的 state 里。
    """
    outputs = state.get("task_outputs") or {}
    deps = state.get("depends_on") or []
    return {dep: outputs[dep] for dep in deps if dep in outputs}


def pack_result(scene: str, data) -> dict:
    return {"task_results": [{"scene": scene, "data": data.model_dump()}]}
