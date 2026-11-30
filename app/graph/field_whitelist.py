"""场景字段白名单：从 app/schemas/scenes.py 的 model_fields 自动取，再叠加中文别名。

用途：
- executor 在任务执行前核验 task["reason"] 声称的上游字段是否在白名单内，
  不在 → 判定为假依赖，剥离该 depends_on 边。
- 评测 rules.py 复用同一口径检测 plan 里的假依赖。

白名单是「字段存在性」校验，不判断该字段是否被上游真正产出（那是运行时语义，
此处只保证 reason 不引用不存在的字段）。
"""
import re

from app.schemas import scenes

# 各场景的顶层 Pydantic 模型（只取对外产出的 plan 模型，不取嵌套子模型）
_SCENE_MODELS = {
    "pack": scenes.PackPlan,
    "meal": scenes.MealPlan,
    "repair": scenes.RepairPlan,
    "doc": scenes.DocReview,
    "schedule": scenes.SchedulePlan,
}

# 中文/别名 → 规范英文字段名。覆盖 reason 里常见的中文括注与 planner.md 清单外别名。
_ALIASES = {
    # pack
    "行李清单": "items", "清单": "items", "分组": "items", "items": "items",
    "出发日期": "departure_date",
    "天数": "days", "天": "days",
    "目的地": "destination",
    "天气": "weather",
    "最易忘": "reminders", "提醒": "reminders",
    # meal
    "菜谱": "recipes", "菜": "recipes",
    "易变质": "expire_priority", "优先消耗": "expire_priority",
    "采购": "shopping", "购物": "shopping", "shopping_list": "shopping",
    "提示": "note",
    # repair
    "现象": "symptom_summary", "症状": "symptom_summary", "symptoms": "symptom_summary",
    "步骤": "steps", "维修步骤": "steps",
    "能否自修": "can_self_fix", "能否自己处理": "can_self_fix",
    "风险": "risk",
    "报修建议": "service_hint", "建议报修": "service_hint", "advice": "service_hint",
    # doc
    "概要": "summary",
    "关键时间": "key_dates", "时限": "key_dates",
    "押金": "money_terms", "费用": "money_terms", "钱": "money_terms",
    "风险条款": "risks",
    "建议": "action_suggestions", "行动建议": "action_suggestions",
    "需补充": "needs_input", "待补充": "needs_input", "要点": "key_points",
    # schedule
    "冲突": "conflicts",
    "日程": "plan", "时间线": "plan",
    "排程建议": "tips",
}

# 别名短语（可能含多字）按长度降序匹配，避免「采购」被「采购」先吃后又匹配子串
_ALIAS_ITEMS = sorted(_ALIASES.items(), key=lambda kv: -len(kv[0]))


def _build_whitelist() -> dict[str, set[str]]:
    wl: dict[str, set[str]] = {}
    for scene, model in _SCENE_MODELS.items():
        fields = set(model.model_fields.keys())
        wl[scene] = fields
    # 把别名的规范名也并入对应场景（按别名归属推断：所有场景都收一份，
    # 但 extract_claimed 只在上游场景的集合里校验，误并无害——因为是从 reason 抽取后
    # 用上游白名单过滤）。为精确，这里把别名规范名加到「可能产出它」的场景。
    # 简化：每个场景的白名单 = model_fields ∪ {该场景相关别名的规范名}。
    pack_extra = {"items", "departure_date", "days", "destination", "weather", "reminders"}
    meal_extra = {"recipes", "expire_priority", "shopping", "note"}
    repair_extra = {"symptom_summary", "steps", "can_self_fix", "risk", "service_hint",
                    "symptoms", "advice"}
    doc_extra = {"summary", "key_dates", "money_terms", "risks", "action_suggestions",
                 "disclaimer", "needs_input", "key_points"}
    sched_extra = {"conflicts", "plan", "tips"}
    wl["pack"] |= pack_extra
    wl["meal"] |= meal_extra
    wl["repair"] |= repair_extra
    wl["doc"] |= doc_extra
    wl["schedule"] |= sched_extra
    return wl


FIELD_WHITELIST: dict[str, set[str]] = _build_whitelist()

# 英文蛇形字段标识（reason 里直接写英文）
_EN_TOKEN_RE = re.compile(r"[a-z][a-z0-9_]{1,}")
_TASK_ID_RE = re.compile(r"^t\d+$")
# 场景名不是字段名：reason 写「用 pack 产出的出发日期」时，pack 不应被当成声明字段，
# 否则白名单内的真实字段（如 departure_date）会被场景名 token 连带判成假依赖。
_SCENE_NAMES = {"pack", "meal", "repair", "doc", "schedule"}


def extract_claimed_fields(reason: str) -> set[str]:
    """从 reason 文本里抽取声称的上游字段名（英文标识 + 中文别名映射）。

    只抽取，不判断对错；调用方用对应上游场景的白名单过滤。
    """
    claimed: set[str] = set()
    text = reason or ""
    # 1) 英文蛇形标识（排除 t1/t2 这类任务 id 与 pack/repair 等场景名）
    for tok in _EN_TOKEN_RE.findall(text.lower()):
        if _TASK_ID_RE.match(tok) or tok in _SCENE_NAMES:
            continue
        claimed.add(tok)
    # 2) 中文别名 → 规范名
    for alias, canonical in _ALIAS_ITEMS:
        if alias in text:
            claimed.add(canonical)
    return claimed


def find_fake_deps(tasks: list[dict]) -> list[tuple[str, str, str]]:
    """扫描所有任务，返回 [(task_id, dep_id, 违规字段), ...]。

    判定（按边）：task→dep 这条边保留，当且仅当 task 在 reason 里声称的字段
    与 dep 场景的字段白名单**有交集**（即 task 确实用到了 dep 产出的某个字段）。
    若声称字段与该 dep 白名单无交集 → 这条边是假依赖，剥离。
    reason 未声称任何字段 → 不在此判假（由 executor 的 missing_reason_field 规则处理）。

    多依赖任务（如同时依赖 meal + pack）只有在「每个上游都被用到至少一个字段」时
    才全部保留，避免把 A 的字段误判为 B 不产出而误伤整条边。
    """
    by_id = {t["id"]: t for t in tasks}
    fakes: list[tuple[str, str, str]] = []
    for t in tasks:
        deps = t.get("depends_on") or []
        if not deps:
            continue
        claimed = extract_claimed_fields(t.get("reason", ""))
        if not claimed:
            continue
        for dep in deps:
            up = by_id.get(dep)
            if not up:
                continue
            wl = FIELD_WHITELIST.get(up.get("scene"), set())
            if not (claimed & wl):
                # 该 dep 不产出 task 声称的任何字段 → 这条边无字段依据，判假依赖
                bad = next(iter(claimed))  # 任取一个声称字段作为违规代表
                fakes.append((t["id"], dep, bad))
    return fakes


# 同源字段：pack 的这些值是 planner 从用户问句解析后直接传入 inputs 的，
# 不是 pack 运行时新产出的信息 → schedule 依赖 pack 拿它们属于「信息绕一圈」。
SAME_SOURCE_FIELDS = {"departure_date", "destination", "days"}


def find_same_source_deps(tasks: list[dict]) -> list[tuple[str, str, str]]:
    """同源假依赖：schedule 声称要用 pack 的 departure_date/destination/days。

    这些字段在 pack 白名单内（交集判据会放行），所以 find_fake_deps 抓不到——
    必须单独拦。判定：
    - 下游 task.scene == "schedule"；
    - reason 声称的字段 ∩ SAME_SOURCE_FIELDS 非空；
    - 且该 schedule 声称的、属于 pack 产出的字段**全部**落在 SAME_SOURCE_FIELDS 内
      （即没有同时声称 weather / items / reminders 等 pack 运行时真实产出字段）；
    → 指向 pack 的那条边判同源假依赖，剥离、降级并行，事件记 same_source。

    返回 [(task_id, dep_id, 违规字段), ...]。
    """
    by_id = {t["id"]: t for t in tasks}
    bad: list[tuple[str, str, str]] = []
    pack_wl = FIELD_WHITELIST.get("pack", set())
    for t in tasks:
        if t.get("scene") != "schedule":
            continue
        deps = t.get("depends_on") or []
        if not deps:
            continue
        claimed = extract_claimed_fields(t.get("reason", ""))
        ss = claimed & SAME_SOURCE_FIELDS
        if not ss:
            continue
        pack_claimed = claimed & pack_wl
        # 若 schedule 声称的 pack 字段里还有非同源字段（weather/items/reminders…），
        # 说明存在真实依赖，不剥离（避免误伤合法的 weather 依赖）。
        if pack_claimed and not (pack_claimed <= SAME_SOURCE_FIELDS):
            continue
        field = next(iter(ss))
        for dep in deps:
            up = by_id.get(dep)
            if up and up.get("scene") == "pack":
                bad.append((t["id"], dep, field))
    return bad
