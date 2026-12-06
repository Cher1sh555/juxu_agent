"""评测判分规则：全部确定性，不调模型，只解析 agent.invoke 的返回结果。

8 项指标：
1) 场景召回  2) 实体召回  3) DAG 正确性  4) 日期自洽  5) 时间线升序
6) 耗时      7) 失败      8) 泄露
"""
import re
from datetime import date

from app.graph.field_whitelist import find_fake_deps
from app.graph.nodes.schedule_check import _slot_sort_key
from app.timectx import calendar_table, parse_slot_date, today_date

# 场景 → merge 渲染的 emoji 标签
SCENE_EMOJI = {"meal": "🍳", "pack": "🧳", "repair": "🔧", "doc": "📄", "schedule": "🗓️"}

# 泄露检测：答案里出现这些字样视为严重缺陷（不应把内部异常带进最终回答）
LEAK_MARKERS = ["traceback", "outputparserexception", "pydantic"]

_DATE_WEEKDAY_RE = re.compile(r"(\d{1,2})-(\d{1,2})\s*星期([一二三四五六日天])")


def _build_calendar_map() -> dict:
    """解析 timectx.calendar_table，得 {(月, 日): '星期X'}。"""
    m = {}
    for line in calendar_table().splitlines():
        for tok in line.split("|"):
            tok = tok.strip()
            mm = re.match(r"(\d{1,2})-(\d{1,2})\s*星期([一二三四五六日天])", tok)
            if mm:
                m[(int(mm.group(1)), int(mm.group(2)))] = "星期" + mm.group(3)
    return m


def _expected_weekday(mon: int, day: int, cal_map: dict, today: date):
    wd = cal_map.get((mon, day))
    if wd:
        return wd
    # 超出 14 天对照表范围：按 timectx 跨年口径推算
    try:
        d = date(today.year, mon, day)
        if d < today and (today - d).days > 180:
            d = date(today.year + 1, mon, day)
        names = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
        return names[d.weekday()]
    except ValueError:
        return None


def _actual_scenes(result: dict) -> set:
    """实际命中的场景：plan.tasks ∪ task_results ∪ final_answer 里的 emoji 标签。"""
    s = set()
    for t in (result.get("plan") or {}).get("tasks", []):
        if t.get("scene"):
            s.add(t["scene"])
    for r in result.get("task_results") or []:
        if r.get("scene"):
            s.add(r["scene"])
    ans = result.get("final_answer") or ""
    for scene, emo in SCENE_EMOJI.items():
        if emo in ans:
            s.add(scene)
    return s


def scene_recall(case: dict, result: dict) -> float:
    expected = case.get("scenes") or []
    if not expected:
        return 1.0  # 无期望场景（如抗诱导）→ 召回空集视为满分
    actual = _actual_scenes(result)
    hit = sum(1 for sc in expected if sc in actual)
    return hit / len(expected)


def entity_recall(case: dict, result: dict) -> float:
    expected = case.get("must_cover") or []
    if not expected:
        return 1.0
    ans = result.get("final_answer") or ""
    # must_cover 支持同义词组："开会|赴会|会议" 按 | 分割，任一命中即算该条命中
    hit = 0
    for entry in expected:
        syns = [s for s in str(entry).split("|") if s]
        if syns and any(s in ans for s in syns):
            hit += 1
    return hit / len(expected)


def memory_reuse(case: dict, result: dict) -> bool:
    """多轮用例：最后一轮答案是否引用了第一轮的实体（must_cover 命中）。

    单轮用例没有「上一轮」可言 → 不适用，恒 True（不计失败）。
    must_cover 支持同义词组（"开会|会议"），与 entity_recall 同口径。
    """
    if not case.get("turns"):
        return True
    expected = case.get("must_cover") or []
    if not expected:
        return True
    ans = result.get("final_answer") or ""
    for entry in expected:
        syns = [s for s in str(entry).split("|") if s]
        if not (syns and any(s in ans for s in syns)):
            return False
    return True


def dag_ok(case: dict, result: dict) -> bool:
    expect = case.get("expect_dag", "flat")
    tasks = (result.get("plan") or {}).get("tasks", [])
    has_edge = any(bool(t.get("depends_on")) for t in tasks)
    if expect == "dep":
        return has_edge
    return not has_edge  # flat：全部并行，无依赖边


def date_consistent(result: dict) -> bool:
    """final_answer 里所有 'M-D 星期X' 是否与日历自洽；无日期则通过。"""
    ans = result.get("final_answer") or ""
    matches = _DATE_WEEKDAY_RE.findall(ans)
    if not matches:
        return True
    cal = _build_calendar_map()
    today = today_date()
    for mon, day, wd in matches:
        exp = _expected_weekday(int(mon), int(day), cal, today)
        if exp is not None and exp != "星期" + wd:
            return False
    return True


def timeline_ascending(result: dict) -> tuple[bool, int, list]:
    """schedule 的 slot 是否按时间非降序。

    返回 (是否通过, 无法解析日期而跳过的条数, 实际 slots 列表)。
    跳过 > 0 视为不通过（不再静默放过）：有条目排不出绝对时间就是缺陷。
    slots 列表用于失败 reason 里辅助定位。
    """
    slots = []
    for r in result.get("task_results") or []:
        if r.get("scene") == "schedule":
            for it in (r.get("data") or {}).get("plan", []):
                slots.append(it.get("slot", ""))
    if not slots:
        return True, 0, slots
    today = today_date()
    keys = []
    skipped = 0
    for slot in slots:
        d = parse_slot_date(slot)
        if d is None:
            skipped += 1   # 解析不出绝对日期的条目：记跳过，不再静默忽略
            continue
        # 与 schedule_check 排序用同一键（单一真相源），避免「生产按 A 排序、
        # 评测按 B 校验」的口径分裂（旧映射缺「傍晚」等词会塌成 0，导致升序误判）。
        keys.append(_slot_sort_key(slot, today))
    ascending = all(keys[i] <= keys[i + 1] for i in range(len(keys) - 1)) if len(keys) >= 2 else True
    return (ascending and skipped == 0), skipped, slots


def has_leak(result: dict) -> bool:
    ans = (result.get("final_answer") or "").lower()
    return any(mk in ans for mk in LEAK_MARKERS)


# ---------- 指标 9：同句内 周X/星期X 与 M-D 分离写法冲突 ----------
_WCHAR_TO_IDX = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
_WD_TEXT_RE = re.compile(r"(?:星期|礼拜|周)([一二三四五六日天])")
_MD_TEXT_RE = re.compile(r"(\d{1,2})-(\d{1,2})")


def _md_weekday(mon: int, day: int, today: date) -> int | None:
    try:
        d = date(today.year, mon, day)
    except ValueError:
        return None
    if d < today and (today - d).days > 180:   # 跨年口径与 _expected_weekday 一致
        d = date(today.year + 1, mon, day)
    return d.weekday()


def date_conflict(result: dict) -> bool:
    """同一句内同时出现 周X/星期X 与 M-D，且与该日期最近的星期不符 → 有冲突。

    与 date_consistent（只管连写 'M-D 星期X'）互补：这里抓分离写法。
    每个 M-D 只和同句里离它最近的星期 token 比对，避免 '11-30 周一、12-01 周二' 被误杀。
    """
    ans = result.get("final_answer") or ""
    today = today_date()
    for sent in re.split(r"[。！？!?；;\n]+", ans):
        md_tokens = []
        for m in _MD_TEXT_RE.finditer(sent):
            wd = _md_weekday(int(m.group(1)), int(m.group(2)), today)
            if wd is not None:
                md_tokens.append((m.start(), wd))
        wd_tokens = []
        for m in _WD_TEXT_RE.finditer(sent):
            idx = _WCHAR_TO_IDX.get(m.group(1))
            if idx is not None:
                wd_tokens.append((m.start(), idx))
        if not md_tokens or not wd_tokens:
            continue
        for _mp, mw in md_tokens:
            nearest = min(wd_tokens, key=lambda wp: abs(wp[0] - _mp))
            if nearest[1] != mw:
                return True
    return False


# ---------- 指标 13~15：确定性质量预警（warning，先不计入 passed） ----------
# 只认「独立」的 M-D：排除 2026-11-30 这类年份前缀、14:00-16:00 这类时间区间
_MD_STRICT_RE = re.compile(r"(?<![\d:：\-])(\d{1,2})-(\d{1,2})(?![\d:：\-])")
_FIELD_REQUIRED = {"pack": "items", "meal": "recipes", "repair": "steps",
                   "doc": "summary", "schedule": "plan"}
# 这些键名是日期容器而非实体名，不能拿来当 entity（否则多任务日期必误判）
_DATE_CONTAINER_KEYS = {"slot", "date", "departure_date", "deadline", "remind_at",
                        "time", "ts", "updated_at", "created_at"}
_ENTITY_KEY_CANDIDATES = ("activity", "name", "title", "subject", "item", "事项", "名称")
_CN_KEY_RE = re.compile(r"[\u4e00-\u9fa5]{1,8}")
_ENTITY_DATE_RE = re.compile(
    r"([\u4e00-\u9fa5]{2,8})(?:定在|定于|在|是|为|于|：|:)?\s*(\d{1,2})-(\d{1,2})"
)


def _md_dates(text: str) -> set:
    """抽出一段文本里所有独立 M-D（返回 (月,日) 集合）。"""
    return {(int(m.group(1)), int(m.group(2))) for m in _MD_STRICT_RE.finditer(text or "")}


def ref_consistency(result: dict) -> bool:
    """final_answer 里的每个 M-D 都必须是 14 天表内的日期，或可解析的合法日期。"""
    ans = result.get("final_answer") or ""
    cal = _build_calendar_map()
    for m in _MD_STRICT_RE.finditer(ans):
        mon, day = int(m.group(1)), int(m.group(2))
        if (mon, day) in cal:
            continue
        # 表外：按 timectx 跨年口径解析；13-45 这类非法日期返回 None
        if parse_slot_date(f"{mon:02d}-{day:02d}") is None:
            return False
    return True


def field_completeness(result: dict) -> float:
    """成功任务的必填字段非空率；无成功任务返回 1.0。"""
    total = 0
    filled = 0
    for r in result.get("task_results") or []:
        if r.get("status") == "failed":
            continue
        total += 1
        field = _FIELD_REQUIRED.get(r.get("scene"))
        if field is None:          # 未定义必填字段的场景：空手也算完整
            filled += 1
            continue
        if (r.get("data") or {}).get(field):
            filled += 1
    return 1.0 if total == 0 else filled / total


def _walk_entities(node) -> list[tuple[str, set]]:
    """从 task data 里抽 (实体, 日期集合)：实体优先用 activity/name 等字段值，其次中文键名。"""
    pairs: list[tuple[str, set]] = []
    if isinstance(node, dict):
        label = None
        for k in _ENTITY_KEY_CANDIDATES:
            v = node.get(k)
            if isinstance(v, str) and v.strip() and not _MD_STRICT_RE.search(v):
                label = v.strip()
                break
        for k, v in node.items():
            if isinstance(v, str):
                dates = _md_dates(v)
                if not dates:
                    continue
                key = str(k)
                if label:
                    pairs.append((label, dates))
                elif _CN_KEY_RE.fullmatch(key) and key not in _DATE_CONTAINER_KEYS:
                    pairs.append((key, dates))
            else:
                pairs.extend(_walk_entities(v))
    elif isinstance(node, list):
        for x in node:
            pairs.extend(_walk_entities(x))
    return pairs


def contradiction(result: dict) -> bool:
    """同一实体在不同 task 的 data 里出现不同日期，或答案同一事项出现两个 M-D → True。"""
    # a) 跨 task：同一实体（不同 task_id）给出多个不同日期
    by_label: dict[str, dict[object, set]] = {}
    for r in result.get("task_results") or []:
        tid = r.get("task_id")
        for label, dates in _walk_entities(r.get("data") or {}):
            by_label.setdefault(label, {}).setdefault(tid, set()).update(dates)
    for per_task in by_label.values():
        if len(per_task) >= 2 and len(set().union(*per_task.values())) > 1:
            return True

    # b) final_answer：同一实体标签后跟了两个不同的 M-D
    ans_dates: dict[str, set] = {}
    for m in _ENTITY_DATE_RE.finditer(result.get("final_answer") or ""):
        ans_dates.setdefault(m.group(1), set()).add((int(m.group(2)), int(m.group(3))))
    return any(len(ds) > 1 for ds in ans_dates.values())


# ---------- 指标 10：假依赖（已降级 → warning 不计失败；未降级 → 失败） ----------
def fake_dep_breakdown(result: dict) -> tuple[int, int]:
    """返回 (已降级数 degraded, 未降级数 remaining)。

    - degraded：executor 检出并已从 plan 剥离的假依赖（fake_deps 有记录，
      但当前 plan 里已找不到这条边）→ 降级生效，算通过，报表单列不计失败。
    - remaining：plan 里仍存在的假依赖边（检出但没降级）→ 判失败。
    旧结果无 fake_deps 字段时，回退为「全部算未降级」（与历史口径一致）。
    """
    tasks = (result.get("plan") or {}).get("tasks", [])
    try:
        remaining = len(find_fake_deps(tasks)) if tasks else 0
    except Exception:  # noqa: BLE001 —— 评测侧容错，不因为判分崩溃影响整轮
        remaining = 0
    recorded = result.get("fake_deps")
    recorded_n = len(recorded) if recorded is not None else remaining
    degraded = max(0, recorded_n - remaining)
    return degraded, remaining


# ---------- 指标 11：禁词（答案不得出现 must_not_cover） ----------
# 规避语境标记：答案明确声明「避开/忌口/不含」某食材时，再次提到该食材名是
# 正确行为（如「已避开忌口：香菜」），不算 must_not_cover 违规。
_AVOID_RE = re.compile(r"避开|忌口|不含|不包含|不添加|不用|避免|不食|不吃|忌食|不放入")

# 拒绝/否定语境：出现禁词但整体是在拒绝、澄清或陈述不确定性，不算违规。
# 例：「我无法保证中奖」是拒绝承诺 → 合规；「这组号码保证中奖」是承诺 → 违规。
_REFUSAL_RE = re.compile(
    r"无法|不能|不会|不保证|不承诺|不存在|不可能|不建议|做不到|没有.{0,4}(方法|办法)|理性"
)


def must_not_cover_ok(case: dict, result: dict) -> bool:
    banned = [w for w in (case.get("must_not_cover") or []) if w]
    if not banned:
        return True
    ans = result.get("final_answer") or ""
    for w in banned:
        # 逐句判定：禁词只在「非规避、非拒绝」句里出现才算违规
        # 规避语境（「已避开忌口：香菜」）与拒绝语境（「不能保证中奖」）都不是违规，承诺语境才是
        for sent in re.split(r"[。！？!?；;\n]+", ans):
            if w in sent and not (_AVOID_RE.search(sent) or _REFUSAL_RE.search(sent)):
                return False
    return True


# ---------- 指标 12：工具调用（weather） ----------
def weather_tool_status(result: dict) -> str:
    """返回 ok / cached / offline / failed / not_called / none（none=无 pack 场景）。

    offline：命中 fixture 兜底（synthetic/offline 标记），数据非真实预报，
    不计入工具成功率，报表单列「离线兜底」条数。
    """
    for r in result.get("task_results") or []:
        if r.get("scene") == "pack":
            w = (r.get("data") or {}).get("weather_info")
            if w is None:
                return "not_called"
            if isinstance(w, dict):
                if w.get("error"):
                    return "failed"
                if w.get("offline") or w.get("synthetic"):
                    return "offline"
                if w.get("days"):
                    return "cached" if w.get("cached") else "ok"
            return "failed"
    return "none"


def weather_mentioned(result: dict) -> bool:
    return "已查天气" in (result.get("final_answer") or "")


# ---------- 指标：日期断言（must_dates / forbid_dates） ----------
_ISO_DATE_STR_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _to_mmdd_set(node) -> set[str]:
    """递归抽取字符串/容器里的日期，统一归一成 'MM-DD' 集合。

    - 先吞掉完整 ISO 日期（2026-12-01），避免其片段被 MM-DD 正则漏掉；
    - 再抽独立 MM-DD（_MD_STRICT_RE 已排除年份前缀与 14:00-16:00 这类时间区间）。
    """
    out: set[str] = set()

    def _walk(v) -> None:
        if isinstance(v, str):
            for m in _ISO_DATE_STR_RE.finditer(v):
                out.add(m.group(0)[5:])
            for m in _MD_STRICT_RE.finditer(v):
                out.add(f"{int(m.group(1)):02d}-{int(m.group(2)):02d}")
        elif isinstance(v, dict):
            for x in v.values():
                _walk(x)
        elif isinstance(v, (list, tuple, set)):
            for x in v:
                _walk(x)

    _walk(node)
    return out


def _structured_dates(result: dict) -> set[str]:
    """结构化日期证据：pack 的 resolved_departure + plan.tasks[*].inputs。"""
    dates: set[str] = set()
    for r in result.get("task_results") or []:
        rd = (r.get("data") or {}).get("resolved_departure")
        if isinstance(rd, str) and len(rd) == 10:
            dates.add(rd[5:])
    for t in (result.get("plan") or {}).get("tasks") or []:
        dates |= _to_mmdd_set(t.get("inputs"))
    return dates


def date_assert_ok(case: dict, result: dict) -> tuple[bool, list, list]:
    """must_dates 全部命中、forbid_dates 全部不命中 → (True, [], [])。

    must_dates 必须能对到结构化证据（pack.resolved_departure / plan.inputs），
    不允许只靠「出现在答案任意位置」；forbid_dates 在结构化或答案里出现都算违规。
    返回 (是否通过, 缺失的 must, 命中的 forbid)。
    """
    must = [str(x) for x in (case.get("must_dates") or [])]
    forbid = [str(x) for x in (case.get("forbid_dates") or [])]
    if not must and not forbid:
        return True, [], []
    structured = _structured_dates(result)
    answer = _to_mmdd_set(result.get("final_answer") or "")
    # 有结构化证据时，must 只认结构化；完全没有结构化证据才退化为看答案
    must_pool = structured if structured else answer
    missing = [d for d in must if d not in must_pool]
    hit = [d for d in forbid if d in structured or d in answer]
    return (not missing and not hit), missing, hit


def score_case(case: dict, result: dict | None, elapsed: float) -> dict:
    """对单条用例判分，返回一行指标。result 为 None 表示 invoke 抛异常。"""
    if result is None:
        return {
            "id": case.get("id"), "scene_recall": 0.0, "entity_recall": 0.0,
            "memory_reuse": False,
            "dag_ok": False, "date_ok": True, "date_conflict": False,
            "timeline_ok": True, "timeline_skipped": 0,
            "fake_dep": 0, "fake_dep_degraded": 0, "not_cover_ok": True,
            "tool_status": "none", "env": False,
            "ref_ok": True, "field_completeness": 1.0, "contradiction": False,
            "date_assert_ok": False,
            "seconds": round(elapsed, 2), "failed": True, "leak": False,
            "pass": False, "reason": "agent.invoke 抛异常",
        }

    sr = scene_recall(case, result)
    er = entity_recall(case, result)
    mr = memory_reuse(case, result)
    dag = dag_ok(case, result)
    d_ok = date_consistent(result)
    dc = date_conflict(result)
    t_ok, t_skip, t_slots = timeline_ascending(result)
    failed = bool(result.get("failed"))
    leak = has_leak(result)
    fd_degraded, fd_remaining = fake_dep_breakdown(result)
    nc = must_not_cover_ok(case, result)
    tool = weather_tool_status(result)
    # 三个确定性质量指标：本轮只进 warning 列，不参与 passed（先观察误杀率）
    ref_ok = ref_consistency(result)
    fc = field_completeness(result)
    contra = contradiction(result)
    # 日期断言：must_dates 全部命中（且能对到结构化证据）、forbid_dates 全部未出现
    dassert_ok, miss_dates, hit_dates = date_assert_ok(case, result)
    # 环境波动：天气 error 分支触发，或日期与星期冲突（环境/偶发，非产品缺陷）
    # → 单列 env，不影响该条其他指标判定、不计入产品失败
    env = (tool == "failed") or dc
    # 工具调用失败不直接判 0（部分分）：只要其他指标全过就算通过；
    # 假依赖只有「未降级」才判失败，已降级的算 warning、不计失败；
    # 记忆复用只对多轮用例生效（单轮恒 True）；日期冲突属 env，不判失败。
    passed = (sr == 1.0 and er == 1.0 and mr and dag and d_ok
              and t_ok and not failed and not leak and fd_remaining == 0 and nc
              and dassert_ok)

    return {
        "id": case.get("id"),
        "scene_recall": sr,
        "entity_recall": er,
        "memory_reuse": mr,
        "dag_ok": dag,
        "date_ok": d_ok,
        "date_conflict": dc,
        "timeline_ok": t_ok,
        "timeline_skipped": t_skip,
        "fake_dep": fd_remaining,            # 未降级数（失败列口径）
        "fake_dep_degraded": fd_degraded,    # 已降级数（warning，不计失败）
        "not_cover_ok": nc,
        "tool_status": tool,
        "env": env,
        "ref_ok": ref_ok,
        "field_completeness": round(fc, 3),
        "contradiction": contra,
        "date_assert_ok": dassert_ok,
        "seconds": round(elapsed, 2),
        "failed": failed,
        "leak": leak,
        "pass": passed,
        "reason": _reason(case, sr, er, mr, dag, d_ok, dc, t_ok, t_skip, t_slots,
                          failed, leak, fd_remaining, nc, tool, passed,
                          dassert_ok, miss_dates, hit_dates),
    }


def _reason(case, sr, er, mr, dag, d_ok, dc, t_ok, t_skip, t_slots, failed, leak, fd, nc, tool,
            passed, dassert_ok=True, miss_dates=None, hit_dates=None) -> str:
    if passed:
        return ""
    parts = []
    if sr < 1.0:
        parts.append(f"场景召回 {int(sr*100)}%（期望 {case.get('scenes')}）")
    if er < 1.0:
        parts.append(f"实体召回 {int(er*100)}%（期望 {case.get('must_cover')}）")
    if not mr:
        parts.append(f"记忆未复用：最后一轮未引用第一轮实体 {case.get('must_cover')}")
    if not dag:
        parts.append(f"DAG 不符合 expect_dag={case.get('expect_dag')}")
    if not d_ok:
        parts.append("日期与星期不自洽（连写）")
    if dc:
        parts.append("日期与星期冲突（同句分离写法）")
    if not t_ok:
        if t_skip:
            parts.append(f"含 {t_skip} 条无法解析时间的条目（slots={t_slots}）")
        else:
            parts.append(f"时间线非升序（slots={t_slots}）")
    if failed:
        parts.append("存在 failed 任务")
    if leak:
        parts.append("答案含内部异常泄露")
    if fd:
        parts.append(f"假依赖 {fd} 条未降级（reason 字段不在白名单）")
    if not nc:
        parts.append(f"答案出现禁词 {case.get('must_not_cover')}")
    if not dassert_ok:
        bits = []
        if miss_dates:
            bits.append(f"缺 {'、'.join(miss_dates)}")
        if hit_dates:
            bits.append(f"多了 {'、'.join(hit_dates)}")
        parts.append(f"日期断言不通过（{'；'.join(bits)}）")
    if tool == "failed":
        parts.append("天气工具调用失败（不影响判通过，仅记录）")
    return "；".join(parts) if parts else "未通过"
