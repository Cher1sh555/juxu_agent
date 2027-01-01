"""记忆读取：给 planner / meal / pack 注入跨对话画像。

所有异常内部吞掉并 logging.warning，主链路拿到空画像继续跑，绝不报错。
"""
import logging
import re
from datetime import datetime, timedelta

from app.memory import db

logger = logging.getLogger("juxu.memory")

# 余量类属性关键词：这类事实有时效性，超期不再注入上下文
# 注意：属性名可能是「待消耗食材」「库存」等多种写法，务必覆盖同义表述，
# 否则旧余量会与新一轮的余量同时注入，导致菜谱拿过期食材去做菜。
_STALE_ATTR_KW = ("余量", "剩", "还有", "待消耗", "食材", "库存", "存货")
_STALE_DAYS = 7

# 本轮「现在时」更正：只识别两类高置信声明，宁可漏判不要误判
_CITY_RE = re.compile(r"现在(常住|住在|住|搬(?:到|去)|定居在?)([\u4e00-\u9fa5]{2,6})")
# 能吃了 / 不再吃 → 旧忌口作废（值用 __CLEARED__ 标记）
_CLEAR_DIET_RE = re.compile(r"(现在能|已经能|不再)(吃|喝)([\u4e00-\u9fa5]{1,6})")
# 不吃香菜 → 新增忌口（不是作废）
_NEW_DIET_RE = re.compile(r"不(吃|喝)([\u4e00-\u9fa5]{1,6})")
_NAME_STOP = "了啦呀呢的吧啊哦"


def _grams(s: str) -> set[str]:
    """字符串的 2-gram 集合（中文按字）；长度不足 2 返回空集。"""
    s = s or ""
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) >= 2 else set()


def _overlaps_query(query: str, *texts: str) -> bool:
    qg = _grams(query)
    if not qg:
        return False
    return any(_grams(t) & qg for t in texts if t)


def _neg_iso(ts: str) -> float:
    """把 ISO 时间戳转成负数，便于在升序排序里让「越新越靠前」。解析失败返回 0。"""
    try:
        return -datetime.fromisoformat(ts).timestamp()
    except Exception:  # noqa: BLE001
        return 0.0


def diet_profile(profile: dict) -> dict:
    """meal 用：忌口 / 饮食偏好相关键。"""
    kw = ("忌口", "饮食", "偏好", "过敏", "不吃", "不喝", "少")
    return {k: v for k, v in (profile or {}).items() if any(w in k for w in kw)}


def travel_profile(profile: dict) -> dict:
    """pack 用：家所在城市 / 座位偏好等出行相关键。"""
    kw = ("城市", "座位", "偏好", "出发", "家", "出行", "交通")
    return {k: v for k, v in (profile or {}).items() if any(w in k for w in kw)}


def _clean_name(s: str) -> str:
    """城市/食物名清洗：去掉句尾语气词，超长截断到 4 字（常见城市名长度）。"""
    s = (s or "").strip()
    while s and s[-1] in _NAME_STOP:
        s = s[:-1]
    return s[:4]


def detect_overrides(query: str) -> dict:
    """识别本轮「现在时」更正，返回 {画像键: 新值}；无则返回 {}。

    只允许两类高置信模式，宁可漏判不要误判：
    - 城市：「我现在常住北京了」→ {"常住城市": "北京"}
    - 忌口：「我现在能吃香菜了」→ {"忌口": "__CLEARED__"}（旧忌口作废）
            「我不吃香菜」→ {"忌口": "香菜"}（新增忌口，不作废）
    任何异常吞掉返回 {}，不影响主链路。
    """
    try:
        q = query or ""
        out: dict = {}
        m = _CITY_RE.search(q)
        if m:
            city = _clean_name(m.group(2))
            if len(city) >= 2:
                out["常住城市"] = city
        m2 = _CLEAR_DIET_RE.search(q)
        if m2:
            out["忌口"] = "__CLEARED__"
        else:
            m3 = _NEW_DIET_RE.search(q)
            if m3:
                food = _clean_name(m3.group(2))
                if food:
                    out["忌口"] = food
        return out
    except Exception as e:  # noqa: BLE001 —— 解析失败只当没有更正
        logger.warning("[memory] detect_overrides failed: %s", e)
        return {}


def load_context(query: str) -> dict:
    """返回 {"profile": {k:v}, "facts":[{subject,attr,value}], "note": str}。

    规则：
    - profile 全量读，最多 8 条（超出取 updated_at 最近）
    - facts 只取 active=1；先剔除超 7 天的余量类事实；再按「相关优先、可信次之、新旧最后」排序，取前 5 条
    - note 压缩成一行可注入文本，超过 8 条截断并标注总数
    - 任何异常 → 空画像 + warning 日志，不抛
    """
    empty = {"profile": {}, "facts": [], "note": ""}
    try:
        db.init_db()
        prof_rows = db.load_profile(limit=8)
        # 兜底：值为空或 __CLEARED__（已作废）的画像不注入
        profile = {
            k: v for k, v, _ in prof_rows
            if v and v.strip() and v.strip() != "__CLEARED__"
        }

        active = db.load_active_facts()  # (subject, attr, value, updated_at, source)
        now = datetime.now()
        filtered = []
        for f in active:
            subject, attr, value, updated_at, source = f[0], f[1], f[2], f[3], f[4]
            # 值为空或 __CLEARED__（已作废）的事实不注入
            if not value or not str(value).strip() or str(value).strip() == "__CLEARED__":
                continue
            # 余量类事实超 7 天 → 不注入（时效性过期）
            if attr and any(w in attr for w in _STALE_ATTR_KW):
                try:
                    if updated_at and (now - datetime.fromisoformat(updated_at)) > timedelta(days=_STALE_DAYS):
                        continue
                except Exception:  # noqa: BLE001
                    pass
            filtered.append((subject, attr, value, updated_at, source))

        # 本轮明确的「现在时」更正优先于库里的旧画像：
        # __CLEARED__ → 剔除同名画像与事实；普通值 → 覆盖画像，并剔除含旧值的同名事实
        overrides = detect_overrides(query)
        for k, v in overrides.items():
            if v == "__CLEARED__":
                profile.pop(k, None)
                filtered = [f for f in filtered if k not in (f[0], f[1])]
            else:
                old = profile.get(k)
                profile[k] = v
                filtered = [
                    f for f in filtered
                    if not (k in (f[0], f[1]) and old and str(old) in str(f[2]))
                ]

        # 排序键：(与 query 2-gram 重合 ? 0:1, source=='user' ? 0:1, -updated_at)
        # 先相关、再可信、最后才看新旧
        ranked = sorted(
            filtered,
            key=lambda f: (
                0 if _overlaps_query(query, f[0], f[1], f[2]) else 1,
                0 if f[4] == "user" else 1,
                _neg_iso(f[3]),
            ),
        )
        facts_rows = ranked[:5]

        facts = [{"subject": f[0], "attr": f[1], "value": f[2]} for f in facts_rows]

        # 本轮更正过的键排在最前，避免被 8 条上限挤掉
        items = [f"{k}:{v}" for k, v in overrides.items() if v != "__CLEARED__"]
        items += [f"{k}:{v}" for k, v in profile.items() if k not in overrides]
        items += [f"{f[0]}·{f[1]}:{f[2]}" for f in facts_rows]
        # 「共 N 条」按可用记忆总数（画像全量 + 全部 active facts），而非已展示条数，
        # 这样 profile 超 8 条 / facts 很多时能正确提示有省略。
        total = db.count_profile() + len(active)
        shown = items[:8]
        note = "【用户长期画像】" + "；".join(shown)
        if total > 8:
            note += f"（共 {total} 条，其余略）"
        if not shown:
            note = ""
        if overrides:
            # 冲突时以本轮为准：显式告知模型旧画像已被覆盖，避免继续沿用旧值
            correction = "【本轮更正】" + "；".join(f"{k}={v}" for k, v in overrides.items()) + "（覆盖旧画像，冲突时以本轮为准）"
            note = (note + "\n" + correction) if note else correction
        return {"profile": profile, "facts": facts, "note": note}
    except Exception as e:  # noqa: BLE001 —— 记忆读取失败必须降级为空，不拖垮主链路
        logger.warning("[memory] load_context failed: %s", e)
        return empty
