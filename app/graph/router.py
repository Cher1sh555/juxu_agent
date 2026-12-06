"""意图路由节点：整个 Agent 的大脑，输出 1~5 个场景 + 结构化的入参。

状态：历史实现，已废弃，未接入 builder；当前规划由 planner.py 承担（输出 TaskPlan）。
本文件与 schemas/router.py、prompts/router.md 保留，仅供测试与回滚参考。

注意：系统提示词用 SystemMessage 直接承载，不走 ChatPromptTemplate 模板解析。
原因是 router.md 里的 few-shot 示例含 {ingredients:...} 这类花括号，
一旦走模板会被当成变量名并抛出 KeyError —— 这是真实踩过的坑。
"""
from langchain_core.messages import HumanMessage, SystemMessage

from app.graph.state import JuxuState
from app.llm import get_structured_llm, schema_hint, take_parsed
from app.prompt_loader import load_prompt
from app.schemas.router import RouteDecision

VALID_SCENES = {"meal", "pack", "repair", "doc", "schedule"}


def build_router_messages(query: str):
    return [
        SystemMessage(content=load_prompt("router") + schema_hint(RouteDecision)),
        HumanMessage(content=query),
    ]


def route_node(state: JuxuState) -> dict:
    llm = get_structured_llm(RouteDecision, temperature=0)
    decision: RouteDecision = take_parsed(llm.invoke(build_router_messages(state["query"])))

    # 兜底清洗：模型偶尔会给出不在白名单里的场景名
    intents = [s for s in decision.intents if s in VALID_SCENES] or ["meal"]

    return {
        "intents": intents,
        "slots": decision.slots.model_dump(),
    }
