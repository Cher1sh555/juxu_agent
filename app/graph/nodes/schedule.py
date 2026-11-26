"""插件5：日程冲突识别与优先级重排。"""
from datetime import date

from app.graph.nodes._common import collect_upstream, pack_result, run_scene_llm
from app.graph.nodes.coverage_check import coverage_check, semantic_dedup
from app.graph.nodes.query_dates import resolve_query_anchors
from app.graph.nodes.schedule_check import check_schedule
from app.graph.state import JuxuState
from app.schemas.scenes import SchedulePlan
from app.timectx import today_date

# 响应收敛上限：与 schedule.md 保持一致
_MAX_CONFLICTS = 3
_MAX_MISSING = 2  # 「缺失信息」最多 2 条，其余配额留给「待确认」
_MAX_PLAN = 8


def sanitize_schedule(plan: SchedulePlan, today: date | None = None) -> SchedulePlan:
    """输出前收尾护栏（确定性，不依赖模型自觉）：

    1. 含「假设」的条目 → 在 conflicts 补一条「缺失信息」，并去掉「假设：」前缀，
       避免出现「缺失信息：假设：」双重前缀。
    2. 规范化 conflicts 里已有的「缺失信息：假设：」为单层「缺失信息：」。
    3. conflicts 去重；强制 conflicts ≤ 3、plan ≤ 8，其中「缺失信息」最多 2 条，其余配额留给「待确认」。

    过去项下沉、星期/时刻校验、task 文本对齐由 check_schedule 负责，本函数不再重复。
    """
    missing: list[str] = []
    for item in plan.plan:
        if "假设" in f"{item.task} {item.slot}":
            task_text = item.task.removeprefix("假设：").removeprefix("假设:").strip() or item.task
            msg = f"缺失信息：{task_text}（需向用户确认）"
            if msg not in missing:
                missing.append(msg)

    def _norm(c: str) -> str:
        return c.replace("缺失信息：假设：", "缺失信息：").replace("缺失信息:假设:", "缺失信息:")

    # 语义去重（同类别+同事件+同维度只留最完整的一条），再按优先级配额裁剪到 ≤3
    raw = missing + [_norm(c) for c in plan.conflicts]
    deduped = semantic_dedup(raw)

    # 优先级：A 待确认/待补充（安全 + 事件覆盖，P0）→ B 缺失信息（≤2）→ C 校验修正 → D 其它
    safety = [c for c in deduped if c.startswith(("待确认", "待补充安排"))]
    miss = [c for c in deduped if c.startswith("缺失信息")]
    warn = [c for c in deduped if c.startswith("校验修正")]
    rest = [c for c in deduped if not c.startswith(("待确认", "待补充安排", "缺失信息", "校验修正"))]

    conflicts: list[str] = []
    for c in safety:
        if len(conflicts) >= _MAX_CONFLICTS:
            break
        conflicts.append(c)
    for c in miss[:_MAX_MISSING]:
        if len(conflicts) >= _MAX_CONFLICTS:
            break
        conflicts.append(c)
    for c in warn:
        if len(conflicts) >= _MAX_CONFLICTS:
            break
        conflicts.append(c)
    for c in rest:
        if len(conflicts) >= _MAX_CONFLICTS:
            break
        conflicts.append(c)

    kept = list(plan.plan)[:_MAX_PLAN]
    return SchedulePlan(conflicts=conflicts, plan=kept, tips=plan.tips)


def schedule_node(state: JuxuState) -> dict:
    slots = state.get("slots") or {}
    need = {
        "todo_list": slots.get("todo_list", []),
        "raw_query": state["query"],
    }
    need["upstream"] = collect_upstream(state)  # 上游任务产物按 task id 注入
    plan: SchedulePlan = run_scene_llm(
        scene="schedule",
        schema=SchedulePlan,
        need=need,
        rag_query=None,  # 日程靠推理，不检索知识库
        temperature=0.2,
        events=state.get("events"),
        task_id=state.get("task_id"),
    )
    today = today_date()
    query = state["query"]
    # 用户原句里的日期锚点（代码算好）：注入给模型 + 校验器强制对齐，禁止模型自行推算
    anchors = resolve_query_anchors(query, today)
    plan = check_schedule(plan, today, anchors=anchors)  # 日期/星期/时刻校验 + 锚点对齐 + 时序/排序
    plan = coverage_check(plan, query)                    # 事件覆盖：用户提到的事必须进时间线
    plan = sanitize_schedule(plan)                        # 语义去重 + 假设→缺失信息 + 优先级配额裁剪
    return pack_result("schedule", plan)
