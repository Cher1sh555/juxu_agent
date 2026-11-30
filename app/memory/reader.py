"""记忆读取：给 planner / meal / pack 注入跨对话画像。

所有异常内部吞掉并 logging.warning，主链路拿到空画像继续跑，绝不报错。
"""
import logging
from datetime import datetime, timedelta

from app.memory import db

logger = logging.getLogger("juxu.memory")

# 余量类属性关键词：这类事实有时效性，超期不再注入上下文
_STALE_ATTR_KW = ("余量", "剩", "还有")
_STALE_DAYS = 7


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
        profile = {k: v for k, v, _ in prof_rows}

        active = db.load_active_facts()  # (subject, attr, value, updated_at, source)
        now = datetime.now()
        filtered = []
        for f in active:
            subject, attr, value, updated_at, source = f[0], f[1], f[2], f[3], f[4]
            # 余量类事实超 7 天 → 不注入（时效性过期）
            if attr and any(w in attr for w in _STALE_ATTR_KW):
                try:
                    if updated_at and (now - datetime.fromisoformat(updated_at)) > timedelta(days=_STALE_DAYS):
                        continue
                except Exception:  # noqa: BLE001
                    pass
            filtered.append((subject, attr, value, updated_at, source))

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

        items = [f"{k}:{v}" for k, v in profile.items()]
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
        return {"profile": profile, "facts": facts, "note": note}
    except Exception as e:  # noqa: BLE001 —— 记忆读取失败必须降级为空，不拖垮主链路
        logger.warning("[memory] load_context failed: %s", e)
        return empty
