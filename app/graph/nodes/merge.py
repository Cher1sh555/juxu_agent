"""整合节点：用固定模板把各场景结果拼成一份日程化清单。

刻意不用大模型做最终排版 —— 合并环节再让模型写一遍是最容易凭空加戏的地方。
"""
from app.graph.state import JuxuState

SCENE_CN = {
    "meal": "🍳 饮食与食材",
    "pack": "🧳 出行打包",
    "repair": "🔧 居家自查",
    "doc": "📄 文档要点",
    "schedule": "🗓️ 日程统筹",
}


def _render_meal(d: dict) -> str:
    lines = []
    for r in d.get("recipes", []):
        lines.append(f"- **{r['name']}**（约 {r.get('minutes', 15)} 分钟）：{'、'.join(r.get('use_ingredients', []))}")
        for i, s in enumerate(r.get("steps", []), 1):
            lines.append(f"    {i}. {s}")
    if d.get("expire_priority"):
        lines.append(f"- 优先吃掉：{'、'.join(d['expire_priority'])}")
    if d.get("shopping_list"):
        lines.append(f"- 还需采购：{'、'.join(d['shopping_list'])}")
    if d.get("note"):
        lines.append(f"- 提示：{d['note']}")
    return "\n".join(lines)


def _render_pack(d: dict) -> str:
    lines = []
    for g in d.get("items", []):
        lines.append(f"- **{g['category']}**：{'、'.join(g.get('items', []))}")
    if d.get("reminders"):
        lines.append(f"- 最易忘：{'；'.join(d['reminders'])}")
    if d.get("weather_note"):
        lines.append(f"- 天气提醒：{d['weather_note']}")
    # pack 节点自查天气，末尾固定一行展示；成功/失败两态，无数据则不显示
    w = d.get("weather_info")
    if isinstance(w, dict):
        if w.get("error"):
            lines.append("🌦 天气查询未成功，已按通用标准准备")
        elif w.get("days"):
            rng = w.get("range") or []
            range_str = ""
            if len(rng) >= 2 and isinstance(rng[0], str) and isinstance(rng[1], str):
                range_str = f"{rng[0][5:]}~{rng[1][5:]}"   # "2026-11-30" → "11-30"
            first = w["days"][0]
            detail = (
                f"{w.get('city', '')} {range_str} "
                f"{first.get('desc', '')} {first.get('tmin', '')}~{first.get('tmax', '')}℃、"
                f"降水 {first.get('rain_prob', '')}%"
            )
            if w.get("offline"):
                lines.append(f"🌦 未联网，示例数据（非真实预报）：{detail}")
            elif w.get("cached"):
                lines.append(f"🌦 已查天气（缓存）：{detail}（来自 Open-Meteo）")
            else:
                lines.append(f"🌦 已查天气：{detail}（来自 Open-Meteo）")
    return "\n".join(lines)


def _render_repair(d: dict) -> str:
    lines = [f"- 现象判断：{d.get('symptom_summary', '')}"]
    for i, s in enumerate(d.get("steps", []), 1):
        extra = f"（应看到：{s['expect']}）" if s.get("expect") else ""
        lines.append(f"    {i}. {s['step']}{extra}")
    lines.append(f"- 能否自己处理：{'可以' if d.get('can_self_fix') else '不建议自行处理'}")
    if d.get("risk"):
        lines.append(f"- ⚠️ 风险：{d['risk']}")
    if d.get("service_hint"):
        lines.append(f"- 建议报修：{d['service_hint']}")
    return "\n".join(lines)


def _render_doc(d: dict) -> str:
    # needs_input：doc 节点缺原文时早退，只输出那句索要原文的提示，不渲染正常字段
    if d.get("needs_input"):
        return d.get("summary", "")
    lines = [f"- 概要：{d.get('summary', '')}"]
    for key, label in (
        ("key_dates", "关键时间点"),
        ("money_terms", "钱相关条款"),
        ("risks", "风险条款"),
        ("action_suggestions", "签字前建议"),
    ):
        if d.get(key):
            lines.append(f"- {label}：" + "；".join(d[key]))
    if d.get("disclaimer"):
        lines.append(f"- 说明：{d['disclaimer']}")
    return "\n".join(lines)


def _render_schedule(d: dict) -> str:
    lines = []
    conflicts = d.get("conflicts") or []
    # 紧急动作单独成行（⚠️ 立即 → ⚠️ 先做），其余冲突仍合并成一条「冲突：」
    immediate = [c for c in conflicts if c.startswith("⚠️ 立即")]
    others = [c for c in conflicts if not c.startswith("⚠️ 立即")]
    for c in immediate:
        lines.append("- ⚠️ 先做：" + c[len("⚠️ 立即："):])
    if others:
        lines.append("- 冲突：" + "；".join(others))
    for it in d.get("plan", []):
        lines.append(f"- {it['slot']} → {it['task']}")
    if d.get("tips"):
        lines.append("- 建议：" + "；".join(d["tips"]))
    return "\n".join(lines)


RENDERERS = {
    "meal": _render_meal,
    "pack": _render_pack,
    "repair": _render_repair,
    "doc": _render_doc,
    "schedule": _render_schedule,
}


FAILED_HINT = "该模块本次未能生成，已重试仍失败，可稍后重试或补充更多信息"


def _render_result(r: dict) -> str:
    """渲染单条 task_results 条目：成功走场景模板；failed/skipped 只给场景名 + 一句人话，
    绝不把异常栈 / reason 原文带进最终答案（完整异常已写入 logs/agent.log）。"""
    if r.get("status") in ("failed", "skipped"):
        scene = r.get("scene", "")
        return f"【{SCENE_CN.get(scene, scene)}】{FAILED_HINT}"
    renderer = RENDERERS.get(r.get("scene"), lambda d: str(d))
    return renderer(r.get("data", {}))


def merge_node(state: JuxuState) -> dict:
    results = state.get("task_results") or []
    if not results:
        return {"final_answer": "这次没能识别出可执行的生活任务，可以再具体说说要做什么。"}

    # 以 plan.tasks 的顺序为单一渲染基准，避免线程完成顺序导致小节抖动。
    # order = {task_id: idx}，渲染时按升序；failed/skipped 与 needs_input 分流后置。
    plan = state.get("plan") or {}
    tasks = plan.get("tasks", []) if isinstance(plan, dict) else []
    order = {t.get("id"): i for i, t in enumerate(tasks)}

    def _idx(r: dict) -> int:
        return order.get(r.get("task_id"), 9999)

    normal, pending, bad = [], [], []
    for r in results:
        if r.get("status") in ("failed", "skipped"):
            bad.append(r)
        elif (r.get("data") or {}).get("needs_input"):
            pending.append(r)        # 缺原文等索要输入的，单独进【待补充】
        else:
            normal.append(r)

    # 正常结果按 scene 聚合成一个小节；同 scene 多任务不重复标题。
    grouped: dict[str, list[dict]] = {}
    for r in sorted(normal, key=_idx):
        grouped.setdefault(r.get("scene"), []).append(r)
    # 组的先后由组内最小 plan 序号决定（与 plan.tasks 一致）
    scene_order = sorted(grouped, key=lambda s: min(_idx(r) for r in grouped[s]))

    parts = []
    for scene in scene_order:
        body = "\n".join(_render_result(r) for r in grouped[scene])
        parts.append(f"【{SCENE_CN.get(scene, scene)}】\n{body}")

    if pending:
        body = "\n".join(_render_result(r) for r in sorted(pending, key=_idx))
        parts.append(f"【待补充】\n{body}")

    if bad:
        body = "\n".join(_render_result(r) for r in sorted(bad, key=_idx))
        parts.append(body)   # 每条已带【场景名】+ 失败提示，不再套【执行异常】标题，避免双重括号

    labels = "、".join(SCENE_CN.get(s, s) for s in scene_order)
    head = f"已同时处理 {len(scene_order)} 件事：{labels}" if scene_order else "已为你整理如下："
    return {"final_answer": head + "\n\n" + "\n\n".join(parts)}
