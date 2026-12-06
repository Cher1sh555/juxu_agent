"""Executor：按 planner 的 DAG 分层调度场景节点，让跨任务数据真正流动。

调度规则：
- Kahn 分层：入度 0 的任务为第 0 层，整层结束后才进下一层。
- 同层任务用 ThreadPoolExecutor 并发（LLM 是 IO 型），线程数取 min(5, 同层任务数)。
- 上游产物按 task id 注入下游 need["upstream"]：{上游 task_id: {scene, data}}，
  禁止按 inputs 的键名匹配。
- 某任务抛异常 → 标记 failed，其下游全部 skipped 并附原因，无关任务照常执行。
- 环或悬空依赖抛 ValueError，异常信息带完整任务 id 链。

本节点是普通线性节点（planner → executor → merge），分层与并发在本函数内部完成，
不借助 LangGraph 的 Send / 条件边。
"""
import copy
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import ContextVar

from app.graph.field_whitelist import (
    extract_claimed_fields,
    find_fake_deps,
    find_same_source_deps,
)
from app.graph.nodes import doc, meal, pack, repair, schedule
from app.graph.state import JuxuState
from app.schemas.plan import TaskPlan

logger = logging.getLogger("juxu.executor")

# 流式回调通道：SSE 端点在调用 agent.invoke 的线程里 set 本 ContextVar，
# executor_node 读取后传给 execute_plan，从而把任务级事件推给前端（无需改 graph state 契约）。
CURRENT_ON_EVENT: ContextVar = ContextVar("juxu_on_event", default=None)

NODE_MAP = {
    "meal": meal.meal_node,
    "pack": pack.pack_node,
    "repair": repair.repair_node,
    "doc": doc.doc_node,
    "schedule": schedule.schedule_node,
}


def _find_cycle_chain(id_to_task: dict, children: dict) -> str:
    """DFS 找一条环，返回形如 't1 → t2 → t1' 的字符串；无环返回空串。"""
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {tid: WHITE for tid in id_to_task}
    stack: list[str] = []

    def dfs(u: str):
        color[u] = GRAY
        stack.append(u)
        for v in children[u]:
            if color[v] == GRAY:
                idx = stack.index(v)
                return stack[idx:] + [v]
            if color[v] == WHITE:
                res = dfs(v)
                if res:
                    return res
        stack.pop()
        color[u] = BLACK
        return None

    for tid in id_to_task:
        if color[tid] == WHITE:
            res = dfs(tid)
            if res:
                return " → ".join(res)
    return ""


def _build_layers(tasks: list[dict]) -> list[list[dict]]:
    """Kahn 分层，返回 layers: list[list[task]]。

    悬空依赖或成环时抛 ValueError，信息带完整 id 链。
    """
    id_to_task = {t["id"]: t for t in tasks}
    ids = set(id_to_task)

    # 悬空依赖
    for t in tasks:
        for dep in t.get("depends_on", []):
            if dep not in ids:
                raise ValueError(
                    f"任务 {t['id']} 依赖了不存在的任务 {dep}（依赖链：{t['id']} → {dep}）"
                )

    indeg = {t["id"]: 0 for t in tasks}
    children = {t["id"]: [] for t in tasks}
    for t in tasks:
        for dep in t.get("depends_on", []):
            indeg[t["id"]] += 1
            children[dep].append(t["id"])

    layers: list[list[dict]] = []
    remaining = set(ids)
    while remaining:
        layer_ids = [tid for tid in remaining if indeg[tid] == 0]
        if not layer_ids:
            chain = _find_cycle_chain(id_to_task, children) or "未知环"
            raise ValueError(f"任务依赖存在环，不是合法 DAG：{chain}")
        layers.append([id_to_task[tid] for tid in layer_ids])
        for tid in layer_ids:
            remaining.discard(tid)
            for c in children[tid]:
                indeg[c] -= 1
    return layers


def _strip_fake_deps(tasks: list[dict], events: list) -> tuple[list[dict], list]:
    """依赖字段核验（代码级，不靠模型），三条规则都走「剥离边 → 降级并行」同一路径：

    1) task["reason"] 声称的上游字段若不在上游场景的字段白名单里 → 假依赖，剥离该边。
    2) task 有 depends_on 但 reason 未声称任何字段（形如"下游用上游的 <字段英文名>"）
       → 依赖理由缺失，判定不成立，剥离该边，事件记 missing_reason_field。
    3) 同源假依赖：schedule 声称要用 pack 的 departure_date/destination/days → 剥离，
       事件记 same_source（这些字段是 planner 从问句解析传入 pack 的，不是 pack 产出）。

    events 记 fake_dep warning，日志落盘。
    返回 (剥离后的 tasks, 检出列表 [(task_id, dep, label), ...])，
    label 为违规字段名；同源项带 same_source: 前缀。
    """
    fakes = find_fake_deps(tasks)

    # 规则 2：有 depends_on 但 reason 没写出任一字段名 → 整条边不成立
    missing = []
    for t in tasks:
        deps = t.get("depends_on") or []
        if not deps:
            continue
        if not extract_claimed_fields(t.get("reason", "")):
            for dep in deps:
                missing.append((t["id"], dep, "missing_reason_field"))

    # 规则 3：同源假依赖（schedule 拿 pack 的 departure_date/destination/days）
    same_source = [
        (tid, dep, f"same_source:{field}")
        for tid, dep, field in find_same_source_deps(tasks)
    ]

    all_bad = fakes + missing + same_source
    if not all_bad:
        return tasks, all_bad
    bad_pairs = {(tid, dep) for tid, dep, _ in all_bad}
    for t in tasks:
        kept = [d for d in t.get("depends_on", []) if (t["id"], d) not in bad_pairs]
        if kept != t.get("depends_on", []):
            t["depends_on"] = kept
    for tid, dep, label in all_bad:
        logger.warning(
            "依赖已剥离: task=%s dep=%s 原因=%s，降级为并行执行",
            tid, dep, label,
        )
        events.append((time.time(), tid, "fake_dep", f"{dep}:{label}"))
    return tasks, all_bad


def _run_one(fn, task_state: dict, task: dict, events: list):
    """线程内执行单个任务；返回 (kind, payload)，kind ∈ {ok, err}。"""
    events.append((time.time(), task["id"], "start", None))
    try:
        out = fn(task_state)
        return ("ok", out)
    except Exception as e:  # noqa: BLE001 —— 单任务失败不能拖垮整层
        logger.exception("任务 %s 执行失败", task["id"])   # 完整异常栈写日志，不进答案
        return ("err", f"{type(e).__name__}: {e}")


def execute_plan(plan, base_state: dict, node_map: dict | None = None,
                 events: list | None = None, on_event=None,
                 deadline_s: float = 45.0) -> dict:
    """执行 TaskPlan，返回 {"task_results", "task_outputs", "failed", "stats"}。

    - plan：TaskPlan 对象或其 model_dump 后的 dict（含 tasks / user_goal）。
    - node_map：可注入的 {scene: node_fn}，测试用；默认走真实 NODE_MAP。
    - events：可选列表，追加 (timestamp, task_id, phase, info) 执行事件，供日志/断言。
    - on_event：可选回调 on_event(kind, payload)，推送节点/任务级事件（SSE 用）；
      回调异常一律吞掉，绝不影响执行。
    - stats：{task_id: {"attempts": n, "seconds": x}}，attempts = 1 + retry 次数，
      供日志与评测脚本使用，merge 不展示。
    - deadline_s：全局执行预算（秒，默认 45）；超时后未开始的任务直接 skipped。
    """
    node_map = node_map or NODE_MAP
    events = events if events is not None else []
    t0 = time.time()
    deadline_ts = t0 + deadline_s

    def _emit(kind: str, payload: dict) -> None:
        """安全触发事件回调：回调抛异常绝不影响主执行。"""
        if on_event is None:
            return
        try:
            on_event(kind, payload)
        except Exception:  # noqa: BLE001
            logger.warning("on_event 回调失败（忽略）", exc_info=True)

    if isinstance(plan, TaskPlan):
        user_goal = plan.user_goal
        tasks = [t.model_dump() for t in plan.tasks]
    else:
        user_goal = (plan or {}).get("user_goal", "")
        tasks = (plan or {}).get("tasks", [])
    # 深拷贝一份再改：剥离假依赖时原地改 depends_on，回写 state 的是这份降级后的 DAG；
    # planner 原始的假依赖记录在 fake_deps 里返回，评测据此计数（plan 反映真实执行 DAG）。
    tasks = copy.deepcopy(tasks)

    if not tasks:
        return {
            "task_results": [], "task_outputs": {}, "failed": [], "stats": {},
            "plan": {"tasks": [], "user_goal": user_goal}, "fake_deps": [],
        }

    # 结构校验必须在剥离假依赖之前：成环 / 悬空依赖直接抛 ValueError，
    # 不能让「缺失字段理由 → 剥离边」把环或悬空依赖掩盖掉。
    _build_layers(tasks)  # 仅用于校验，结果丢弃；不合法会抛 ValueError

    # P0 假依赖字段核验：reason 引用了不存在的上游字段 → 剥离该边，降级并行
    tasks, fakes = _strip_fake_deps(tasks, events)

    layers = _build_layers(tasks)

    # 事件 a：分层完成、即将执行前，把任务图推给前端（首帧，用于先渲染任务卡）
    _emit("plan", {"tasks": [{"id": t["id"], "scene": t["scene"]} for t in tasks]})

    query = base_state.get("query", "")
    slots = base_state.get("slots") or {}

    task_outputs: dict = {}      # 成功：{task_id: {"scene", "data"}}
    results: list[dict] = []     # 所有任务的 task_results 条目（success / failed / skipped）
    failed: list[dict] = []      # 失败 + 跳过的任务
    status: dict = {}            # task_id -> "success" | "failed" | "skipped"

    def skip_info(task: dict):
        """若本任务有上游已失败/跳过，返回 (上游id, 上游状态)；否则 (None, None)。"""
        for dep in task.get("depends_on", []):
            if status.get(dep) in ("failed", "skipped"):
                return dep, status[dep]
        return None, None

    for layer in layers:
        # 先判定本层里因上游失败而需跳过的任务
        to_run: list[dict] = []
        for task in layer:
            dep_id, dep_status = skip_info(task)
            if dep_id:
                status[task["id"]] = "skipped"
                reason = f"上游任务 {dep_id} {'失败' if dep_status == 'failed' else '未执行'}"
                failed.append({"task_id": task["id"], "scene": task["scene"], "reason": reason})
                results.append({"scene": task["scene"], "task_id": task["id"],
                                "status": "skipped", "reason": reason})
                events.append((time.time(), task["id"], "skipped", reason))
                # 事件 c：任务未执行（上游失败）→ 直接推 done/skipped
                _emit("task_done", {"task_id": task["id"], "scene": task["scene"], "status": "skipped"})
            else:
                to_run.append(task)

        if not to_run:
            continue

        with ThreadPoolExecutor(max_workers=min(5, len(to_run))) as pool:
            future_map = {}
            for task in to_run:
                # 全局预算已用完：不再发起新任务，直接跳过（不阻塞返回）
                if time.time() > deadline_ts:
                    status[task["id"]] = "skipped"
                    reason = "全局超时"
                    failed.append({"task_id": task["id"], "scene": task["scene"], "reason": reason})
                    results.append({"scene": task["scene"], "task_id": task["id"],
                                    "status": "skipped", "reason": reason})
                    events.append((time.time(), task["id"], "skipped", reason))
                    _emit("task_done", {"task_id": task["id"], "scene": task["scene"], "status": "skipped"})
                    continue
                fn = node_map.get(task["scene"])
                task_state = {
                    "query": query,
                    "slots": slots,
                    "inputs": task.get("inputs", {}),   # planner 抽出的入参（destination/days/...），供节点在代码层消费
                    "task_outputs": task_outputs,       # 共享，跨层只读
                    "depends_on": task.get("depends_on", []),
                    "task_id": task["id"],
                    "events": events,                   # 共享，run_scene_llm 往里写 retry
                    "deadline_ts": deadline_ts,         # 全局截止时间，场景模型重试前自查
                }
                if fn is None:
                    # 未知 scene：直接记失败，不提交线程
                    status[task["id"]] = "failed"
                    reason = f"未知场景：{task['scene']}"
                    failed.append({"task_id": task["id"], "scene": task["scene"], "reason": reason})
                    results.append({"scene": task["scene"], "task_id": task["id"],
                                    "status": "failed", "reason": reason})
                    events.append((time.time(), task["id"], "failed", reason))
                    # 事件 c：未知场景直接失败，也要让前端卡片收尾
                    _emit("task_done", {"task_id": task["id"], "scene": task["scene"], "status": "failed"})
                    continue
                # 事件 b：任务即将开始
                _emit("task_start", {"task_id": task["id"], "scene": task["scene"]})
                future_map[pool.submit(_run_one, fn, task_state, task, events)] = task

            for fut in as_completed(future_map):
                task = future_map[fut]
                kind, payload = fut.result()
                events.append((time.time(), task["id"], "end", kind))
                if kind == "err":
                    status[task["id"]] = "failed"
                    reason = f"执行异常：{payload}"
                    failed.append({"task_id": task["id"], "scene": task["scene"], "reason": reason})
                    results.append({"scene": task["scene"], "task_id": task["id"],
                                    "status": "failed", "reason": reason})
                else:
                    tr = (payload or {}).get("task_results", [{}])[0]
                    status[task["id"]] = "success"
                    task_outputs[task["id"]] = {"scene": task["scene"], "data": tr.get("data", {})}
                    results.append({"scene": task["scene"], "task_id": task["id"], "data": tr.get("data", {})})
                # 事件 c：任务结束（成功 / 失败）
                _emit("task_done", {"task_id": task["id"], "scene": task["scene"], "status": status[task["id"]]})

    # stats：每任务 attempts（1 + retry 次数）与耗时（秒），供日志/评测用，merge 不展示。
    # skipped / 未知 scene 的任务没有 start 事件 → attempts=0, seconds=0.0。
    stats: dict = {}
    # events 里既有 4 元组（start/retry/end），也有 dict（phase=usage），这里只按元组统计
    tuple_events = [e for e in events if isinstance(e, tuple) and len(e) >= 4]
    for t in tasks:
        tid = t["id"]
        retries = sum(1 for (_, tk, ph, _) in tuple_events if tk == tid and ph == "retry")
        starts = [ts for (ts, tk, ph, _) in tuple_events if tk == tid and ph == "start"]
        ends = [ts for (ts, tk, ph, _) in tuple_events if tk == tid and ph == "end"]
        seconds = round(ends[-1] - starts[0], 3) if starts and ends else 0.0
        stats[tid] = {
            "attempts": retries + (1 if starts else 0),
            "seconds": seconds,
            "prompt_tokens": 0,
            "completion_tokens": 0,
        }

    # 汇总 token：_common 每次成功调用写一条 phase=usage 的元组，详情在 info dict 里
    usage_total = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "calls": 0}
    for ev in events:
        if not (isinstance(ev, tuple) and len(ev) >= 4 and ev[2] == "usage"):
            continue
        info = ev[3] if isinstance(ev[3], dict) else {}
        pt = int(info.get("prompt_tokens") or 0)
        ct = int(info.get("completion_tokens") or 0)
        usage_total["prompt_tokens"] += pt
        usage_total["completion_tokens"] += ct
        usage_total["calls"] += 1
        tid = ev[1]
        if tid in stats:
            stats[tid]["prompt_tokens"] += pt
            stats[tid]["completion_tokens"] += ct
    usage_total["total_tokens"] = usage_total["prompt_tokens"] + usage_total["completion_tokens"]

    return {
        "task_results": results, "task_outputs": task_outputs, "failed": failed, "stats": stats,
        "usage_total": usage_total,
        # 回写降级后的真实 DAG（假依赖边已清空）与检出的假依赖清单，供 merge / 评测消费
        "plan": {"tasks": tasks, "user_goal": user_goal}, "fake_deps": fakes,
    }


def executor_node(state: JuxuState) -> dict:
    """图节点包装：读 state["plan"]，执行后把结果写回 state。"""
    return execute_plan(state.get("plan") or {}, state, on_event=CURRENT_ON_EVENT.get())
