"""Planner 节点：在 router 的「枚举分类」之上，升级为「带依赖的任务分解」。

router 只输出 intents 列表，五个场景并行、互不影响；planner 额外判断任务间的前提关系，
输出 TaskPlan（DAG），让下游 executor 能按 depends_on 调度。
本文件与 router.py 并存、互不替换，便于回滚；暂不接入 builder（executor 尚未实现）。

提示词用 SystemMessage 直接承载，不走 ChatPromptTemplate：planner.md 含花括号示例，
走模板会被当成变量名抛 KeyError（与 router 同一类已修复 bug）。
"""
import logging

from langchain_core.messages import HumanMessage, SystemMessage

from app.graph.nodes.query_dates import format_query_anchors, resolve_query_anchors
from app.graph.state import JuxuState
from app.llm import get_structured_llm, schema_hint
from app.memory.reader import load_context
from app.prompt_loader import load_prompt
from app.schemas.plan import TaskPlan, validate_dag
from app.timectx import calendar_block, today_date, today_line

logger = logging.getLogger("juxu.planner")

# 视作「出行类」的事实 subject：这些 subject 的 value 可作为目的地候选
_TRAVEL_SUBJECTS = {
    "出差", "答辩", "旅行", "旅游", "游玩", "玩", "返校", "回家", "探亲", "参会", "开会",
}


def _find_destination_from_facts(facts: list[dict]) -> str | None:
    """从记忆 facts 里找一个可用作目的地的值：attr 含「目的地」，或 subject 属出行类。"""
    for f in facts or []:
        value = (f.get("value") or "").strip()
        if not value:
            continue
        attr = f.get("attr") or ""
        subject = f.get("subject") or ""
        if "目的地" in attr or subject in _TRAVEL_SUBJECTS:
            return value
    return None


def _query_has_date(query: str) -> bool:
    try:
        return bool(resolve_query_anchors(query or "", today_date()))
    except Exception:  # noqa: BLE001
        return False


def _find_departure_expr_from_memory(facts: list[dict], profile: dict) -> str | None:
    """query 没有日期时，从记忆 facts/profile 的 value 里找能解析出日期的表达（如「下周一」）。"""
    today = today_date()
    for f in facts or []:
        v = (f.get("value") or "").strip()
        if not v:
            continue
        try:
            anchors = resolve_query_anchors(v, today)
        except Exception:  # noqa: BLE001
            continue
        if any(a.kind == "date" for a in anchors):
            return v
    for v in (profile or {}).values():
        v = str(v or "").strip()
        if not v:
            continue
        try:
            anchors = resolve_query_anchors(v, today)
        except Exception:  # noqa: BLE001
            continue
        if any(a.kind == "date" for a in anchors):
            return v
    return None


def _inject_memory_into_plan(plan: dict, ctx: dict, query: str) -> None:
    """代码层后处理：pack 任务缺 destination / departure_date 时，从长期记忆补全。

    只补 pack、只补模型没给的字段；补到则在 reason 追加「目的地沿用记忆：X」，
    让下游（merge / 日志）可见记忆复用来源。任何异常吞掉，绝不影响规划。
    """
    try:
        facts = (ctx or {}).get("facts") or []
        profile = (ctx or {}).get("profile") or {}
        query_has_date = _query_has_date(query)
        dest = _find_destination_from_facts(facts)
        dep_expr = None if query_has_date else _find_departure_expr_from_memory(facts, profile)
        if not dest and not dep_expr:
            return
        for t in plan.get("tasks") or []:
            if t.get("scene") != "pack":
                continue
            inputs = t.get("inputs") or {}
            changed = False
            if dest and not (inputs.get("destination") or "").strip():
                inputs["destination"] = dest
                t["inputs"] = inputs
                t["reason"] = f"{(t.get('reason') or '')}；目的地沿用记忆：{dest}".lstrip("；")
                changed = True
            if dep_expr and not (inputs.get("departure_date") or "").strip():
                inputs["departure_date"] = dep_expr
                t["inputs"] = inputs
                t["reason"] = f"{(t.get('reason') or '')}；出发日期沿用记忆：{dep_expr}".lstrip("；")
                changed = True
            if changed:
                break  # 同一份 plan 通常只有一个 pack 任务，补第一个即可
    except Exception:  # noqa: BLE001 —— 记忆补全失败不影响规划主链路
        logger.warning("planner 记忆补全失败，跳过", exc_info=True)


def build_planner_messages(query: str):
    sys_content = load_prompt("planner") + schema_hint(TaskPlan) + "\n" + today_line()
    sys_content += "\n" + calendar_block()  # 注入日期对照表，禁止模型自行推算
    anchor_block = format_query_anchors(resolve_query_anchors(query, today_date()))
    if anchor_block:
        sys_content += "\n" + anchor_block  # 注入用户原句里已算好的「事项→日期」锚点
    # 注入用户长期画像（读失败时 note 为空字符串，安全降级，不影响规划）
    note = (load_context(query) or {}).get("note") or ""
    if note:
        sys_content += "\n" + note
    return [
        SystemMessage(content=sys_content),
        HumanMessage(content=query),
    ]


def plan_node(state: JuxuState) -> dict:
    """对一句话做任务分解，返回 {"plan": TaskPlan.model_dump()}；只规划、不执行、不调度。

    输出会经 validate_dag 校验：不合法时把违规项通过 SystemMessage 回灌给模型重试一次；
    重试后仍不合法、或模型返回无法解析的内容时，降级为空计划（不抛异常中断图），
    由 merge 给出兜底话术，确保绝不把异常抛给上层 / FastAPI。
    state 契约：只写 "plan" 这一个 channel。
    """
    try:
        llm = get_structured_llm(TaskPlan, temperature=0)
        messages = build_planner_messages(state["query"])

        plan: TaskPlan = llm.invoke(messages)
        errors = validate_dag(plan)
        if errors:
            feedback = (
                "上一次输出存在以下问题："
                + "；".join(errors)
                + "。请修正这些问题后，重新输出一份完整、合法的 TaskPlan。"
            )
            plan = llm.invoke(messages + [SystemMessage(content=feedback)])
            errors = validate_dag(plan)
            if errors:
                raise ValueError(f"planner 输出校验失败（重试后仍不合法）：{'; '.join(errors)}")

        # P0：模型未必主动复用记忆——pack 缺 destination / departure_date 时，
        # 从长期记忆补全，并在 reason 注明「沿用记忆」，让下游可见复用来源。
        ctx = load_context(state["query"]) or {}
        plan_dump = plan.model_dump()
        _inject_memory_into_plan(plan_dump, ctx, state["query"])
        return {"plan": plan_dump}
    except Exception:  # noqa: BLE001 —— planner 失败必须降级为空计划，绝不能让图崩 / 接口 500
        logger.warning("planner 失败，降级为空计划", exc_info=True)
        return {"plan": {"tasks": [], "user_goal": ""}}
