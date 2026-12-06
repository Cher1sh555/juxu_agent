"""插件4：生活文档（租房合同 / 退改规则 / 通知 / 理赔）风险提炼。"""
import re

from app.graph.nodes._common import collect_upstream, pack_result, run_scene_llm
from app.graph.state import JuxuState
from app.schemas.scenes import DocReview

MAX_CHARS = 12000  # 原型阶段截断，避免超出上下文；正式版可换分块摘要
MIN_DOC_LEN = 30   # 原文短于此值视为未提供真正的合同/通知正文

# query 里已出现的条款片段关键词（多字词在前，避免「押金」先吞掉「押金不退」）
_CLAUSE_KW_RE = re.compile(
    r"押金不退|不退押金|扣押金|违约金|租金涨|涨租金|涨租|提前退租|提前退"
    r"|退租|转租|续租|霸王条款|押金"
)


def _clause_fallback(query: str) -> dict:
    """query 含条款片段但无原文时的确定性兜底：给一般性解读，不许只回「请发原文」。

    不调模型，纯模板；命中关键词决定 money_terms 指向，结论保持明确方向性。
    """
    kws = list(dict.fromkeys(_CLAUSE_KW_RE.findall(query or "")))
    hit = "、".join(kws) if kws else "相关条款"
    return {
        "needs_input": False,
        "summary": (
            f"你提到了合同中的「{hit}」。仅凭片段无法逐条核对，但可先给一般性解读："
            "这类条款通常涉及双方的违约责任与费用结算，是否合理需结合租期、提前退租条件、"
            "房屋状况与签约过程等上下文综合判断。"
        ),
        "key_dates": [],
        "money_terms": [f"留意「{hit}」对应的金额、触发条件与退还/支付节点"],
        "risks": [
            "条款可能单方面加重承租方责任（如提前退租即全额扣押金）",
            "未写入合同的口头承诺不算数，一切以书面约定为准",
            "签字后再主张条款不公平，维权与举证成本较高",
        ],
        "action_suggestions": [
            "不建议直接搬走或单方停止履约，可能构成违约并被扣押金或被追索违约金",
            "先核对合同里该条款的上下文与签字确认情况，再与对方书面协商变更",
            "协商不成可保留聊天与转账记录，咨询专业律师或向住建、消协部门投诉",
        ],
        "disclaimer": "以上为一般性解读，以合同原文为准，不构成法律意见。",
    }


def doc_node(state: JuxuState) -> dict:
    slots = state.get("slots") or {}
    text = (slots.get("doc_text") or "").strip()
    query = state.get("query", "") or ""

    # 缺原文或原文过短（不像合同/通知正文）
    if not text or len(text) < MIN_DOC_LEN:
        # P1：query 已出现条款片段 → 给一般性解读 + 常见风险 + 方向性结论，不许只回索要原文
        if _CLAUSE_KW_RE.search(query):
            return {"task_results": [{"scene": "doc", "data": _clause_fallback(query)}]}
        return {
            "task_results": [
                {
                    "scene": "doc",
                    "data": {
                        "needs_input": True,
                        "summary": "请把合同/通知/退改规则的原文或截图发我，我再逐条提取时间点和风险。",
                    },
                }
            ]
        }

    need = {
        "doc_text": text[:MAX_CHARS],
        "user_question": state["query"],
    }
    need["upstream"] = collect_upstream(state)  # 上游任务产物按 task id 注入
    review: DocReview = run_scene_llm(
        scene="doc",
        schema=DocReview,
        need=need,
        rag_query="租房合同 押金 违约金 退租 退订规则 常见坑",
        temperature=0.1,
        events=state.get("events"),
        task_id=state.get("task_id"),
        deadline_ts=state.get("deadline_ts"),
    )
    return pack_result("doc", review)
