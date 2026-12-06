"""Planner 节点：在旧版 router 的「枚举分类」之上，升级为「带依赖的任务分解」。

旧版 router 只输出 intents 列表，五个场景并行、互不影响；planner 额外判断任务间的前提关系，
输出 TaskPlan（DAG），让下游 executor 能按 depends_on 调度。
router.py 已废弃、未接入 builder；planner 是当前唯一的规划节点（START → planner → …）。

提示词用 SystemMessage 直接承载，不走 ChatPromptTemplate：planner.md 含花括号示例，
走模板会被当成变量名抛 KeyError（与 router 同一类已修复 bug）。
"""
import json
import logging
import re

from langchain_core.messages import HumanMessage, SystemMessage

from app.graph.nodes.query_dates import format_query_anchors, resolve_query_anchors
from app.graph.state import JuxuState
from app.llm import get_structured_llm, schema_hint, take_parsed
from app.memory.reader import load_context
from app.prompt_loader import load_prompt
from app.schemas.plan import TaskPlan, validate_dag
from app.timectx import calendar_block, today_date, today_line

logger = logging.getLogger("juxu.planner")

# 任务 scene 的中文名：判断本轮 query 是否「提到这个任务」的依据之一
_SCENE_CN = {"meal": "饮食", "pack": "出行打包", "repair": "维修", "doc": "文档", "schedule": "日程"}
# 日期类键：改期时允许被修改（见 planner.md「会话延续」第 3 条）
_DATE_KEYS = {"departure_date", "resolved_date", "deadline", "remind_at"}
# 轻量日期表达识别：即便 matter 太短导致 resolve_query_anchors 丢弃锚点（如「那改成周二呢」），
# 也能识别出「本轮提到了日期」，从而允许改日期类键。
_DATE_HINT = re.compile(
    r"(今天|明天|大后天|后天|下下周[一二三四五六日天]|下周[一二三四五六日天]"
    r"|(?:这|本)周[一二三四五六日天]|周[一二三四五六日天]|\d{1,2}-\d{1,2})"
)
# 明确的取消/删除意图：此时允许上一轮任务「消失」，不判违反继承
_CANCEL_WORDS = ("不去了", "取消", "不用了", "删掉", "去掉")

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


def _grams(s: str) -> set[str]:
    """字符串 2-gram 集合；长度不足 2 用整串，空串返回空集。"""
    s = s or ""
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) >= 2 else ({s} if s else set())


def _mentions(query: str, text: str) -> bool:
    """query 是否包含 text：优先子串命中，否则 2-gram 有交集。"""
    if not text:
        return False
    q = query or ""
    if text in q:
        return True
    return bool(_grams(text) & _grams(q))


def _input_strings(inputs: dict) -> list[str]:
    """摊平 inputs 里的字符串值（含列表 / 嵌套 dict），用于判断本轮是否提到该任务。"""
    out: list[str] = []

    def _walk(v) -> None:
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, (list, tuple)):
            for x in v:
                _walk(x)
        elif isinstance(v, dict):
            for x in v.values():
                _walk(x)

    for v in (inputs or {}).values():
        _walk(v)
    return out


def _task_mentioned(prev_task: dict, query: str) -> bool:
    """本轮 query 是否提到该任务的关键实体。

    依据：inputs 的字符串值、scene 中文名、日期改动信号（任务含日期类键且 query 有日期表达）。
    命中任一即视为「提到」，该任务允许被本轮修改；否则必须原样保留。
    """
    q = query or ""
    for s in _input_strings(prev_task.get("inputs") or {}):
        if _mentions(q, s):
            return True
    cn = _SCENE_CN.get(prev_task.get("scene") or "", "")
    if cn and cn in q:
        return True
    inputs = prev_task.get("inputs") or {}
    if any(k in inputs for k in _DATE_KEYS) and _DATE_HINT.search(q):
        return True
    return False


def _format_prev_plan(prev_plan: dict) -> str:
    """把上一轮计划渲染成注入块：每个任务一行（reason 截断 60 字）。"""
    lines = ["\n【上一轮计划】"]
    for t in prev_plan.get("tasks") or []:
        inputs = json.dumps(t.get("inputs") or {}, ensure_ascii=False)
        reason = (t.get("reason") or "")[:60]
        lines.append(f'{t.get("id")} {t.get("scene")} inputs={inputs} reason={reason}')
    return "\n".join(lines)


def plan_patch_ok(prev: dict, new: dict, query: str) -> list[str]:
    """校验「本轮 plan 是否合规地继承上一轮计划」。返回违规描述列表，空列表=合规。

    规则：
    a) prev 里每个 task，若本轮 query 未提到它的关键实体，则 new 里同 id 任务的
       scene 与 inputs 必须与 prev 完全一致（允许新增键，不允许改值/删键）；
    b) prev 里的任务不得消失（用户明确取消/删除时除外）；
    c) 违规时返回具体描述。
    """
    errors: list[str] = []
    prev_tasks = {t.get("id"): t for t in prev.get("tasks") or []}
    new_tasks = {t.get("id"): t for t in new.get("tasks") or []}
    cancel = any(w in (query or "") for w in _CANCEL_WORDS)

    for tid, pt in prev_tasks.items():
        nt = new_tasks.get(tid)
        if nt is None:
            if not cancel:
                errors.append(f"{tid} 在上一轮计划中存在，本轮却消失了（不得丢弃上一轮任务）")
            continue
        if _task_mentioned(pt, query):
            continue  # 用户提到该任务，允许改
        if nt.get("scene") != pt.get("scene"):
            errors.append(
                f"{tid}.scene 由 {pt.get('scene')} 被改成 {nt.get('scene')}，但本轮未提及该任务"
            )
        pi = pt.get("inputs") or {}
        ni = nt.get("inputs") or {}
        for k, pv in pi.items():
            if k not in ni:
                errors.append(f"{tid}.inputs.{k} 被删除（原值 {pv}），但本轮未提及该任务")
            elif ni.get(k) != pv:
                errors.append(
                    f"{tid}.inputs.{k} 由 {pv} 被改成 {ni.get(k)}，但本轮未提及该任务"
                )
    return errors


def _overlay_prev_keep(prev: dict, new_plan: dict, query: str) -> None:
    """代码兜底：把 prev 里「本轮未提及」的任务覆盖回去（保留模型新增的键/任务）。"""
    prev_tasks = {t.get("id"): t for t in prev.get("tasks") or []}
    new_tasks = {t.get("id"): t for t in new_plan.get("tasks") or []}
    tasks = new_plan.setdefault("tasks", [])
    for tid, pt in prev_tasks.items():
        if _task_mentioned(pt, query):
            continue
        nt = new_tasks.get(tid)
        if nt is None:
            tasks.append(dict(pt))
            continue
        nt["scene"] = pt.get("scene")
        merged = dict(pt.get("inputs") or {})
        for k, v in (nt.get("inputs") or {}).items():
            merged.setdefault(k, v)  # prev 已有键强制回原值；仅保留模型新增的键
        nt["inputs"] = merged


def build_planner_messages(query: str, prev_plan: dict | None = None):
    sys_content = load_prompt("planner") + schema_hint(TaskPlan) + "\n" + today_line()
    sys_content += "\n" + calendar_block()  # 注入日期对照表，禁止模型自行推算
    anchor_block = format_query_anchors(resolve_query_anchors(query, today_date()))
    if anchor_block:
        sys_content += "\n" + anchor_block  # 注入用户原句里已算好的「事项→日期」锚点
    # 注入用户长期画像（读失败时 note 为空字符串，安全降级，不影响规划）
    note = (load_context(query) or {}).get("note") or ""
    if note:
        sys_content += "\n" + note
    if prev_plan:  # 同一 session 内继承上一轮计划（无 prev 时不追加，行为与旧版一致）
        sys_content += _format_prev_plan(prev_plan)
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
        prev_plan = state.get("prev_plan")
        llm = get_structured_llm(TaskPlan, temperature=0)
        messages = build_planner_messages(state["query"], prev_plan)

        plan: TaskPlan = take_parsed(llm.invoke(messages))
        errors = validate_dag(plan)
        if errors:
            feedback = (
                "上一次输出存在以下问题："
                + "；".join(errors)
                + "。请修正这些问题后，重新输出一份完整、合法的 TaskPlan。"
            )
            plan = take_parsed(llm.invoke(messages + [SystemMessage(content=feedback)]))
            errors = validate_dag(plan)
            if errors:
                raise ValueError(f"planner 输出校验失败（重试后仍不合法）：{'; '.join(errors)}")

        plan_dump = plan.model_dump()

        # 上一轮计划继承：仅在有 prev_plan 时生效。无 prev 时整段跳过，
        # 行为与改动前 100% 一致（不多调一次 LLM、不引入新分支）。
        # 上一轮是「暂停追问」轮（awaiting_input）时跳过严格继承：本轮用户正是在补充缺失信息，
        # 若仍按「未提及不得改」回填，会把刚补上的 destination 等擦掉。
        if prev_plan and not prev_plan.get("awaiting_input"):
            patch_errors = plan_patch_ok(prev_plan, plan_dump, state["query"])
            if patch_errors:
                patch_feedback = (
                    "上一轮计划继承存在以下问题："
                    + "；".join(patch_errors)
                    + "。请只做用户明确要求的局部修改：未被本轮提及的任务，"
                    "id / scene / inputs 必须与上一轮完全一致，不得丢失上一轮任务。"
                    "重新输出完整 TaskPlan。"
                )
                retry = take_parsed(llm.invoke(messages + [SystemMessage(content=patch_feedback)]))
                if not validate_dag(retry):
                    plan_dump = retry.model_dump()
                    patch_errors = plan_patch_ok(prev_plan, plan_dump, state["query"])
                if patch_errors:
                    # 仍不合规：代码兜底，把未提及任务的 inputs/scene 回填，保留模型对新信息的部分
                    _overlay_prev_keep(prev_plan, plan_dump, state["query"])
                    logger.warning(
                        "上一轮计划继承未通过，已用代码回填未提及任务：%s",
                        "；".join(patch_errors),
                    )

        # P0：模型未必主动复用记忆——pack 缺 destination / departure_date 时，
        # 从长期记忆补全，并在 reason 注明「沿用记忆」，让下游可见复用来源。
        ctx = load_context(state["query"]) or {}
        _inject_memory_into_plan(plan_dump, ctx, state["query"])
        return {"plan": plan_dump}
    except Exception:  # noqa: BLE001 —— planner 失败必须降级为空计划，绝不能让图崩 / 接口 500
        logger.warning("planner 失败，降级为空计划", exc_info=True)
        return {"plan": {"tasks": [], "user_goal": "", "missing": []}}
