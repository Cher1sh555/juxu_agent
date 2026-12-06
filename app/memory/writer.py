"""记忆写入：每轮对话结束后调一次结构化模型，抽取可跨对话复用的稳定信息。

全部 try/except 包裹：任何失败（模型不可用、解析错、写库错）只 logging.warning，
绝不影响主链路返回。代码层额外过滤敏感信息与一次性时间，作为提示词之外的兜底。
"""
import json
import logging
import re

from langchain_core.messages import HumanMessage, SystemMessage

from app.llm import get_structured_llm, schema_hint, take_parsed
from app.memory import db
from app.prompt_loader import load_prompt
from app.schemas.memory import MemoryWrite

logger = logging.getLogger("juxu.memory")

# 敏感信息：手机号 / 身份证 / 银行卡号 —— 命中即丢弃，不入库
_SENSITIVE_RES = [
    re.compile(r"1[3-9]\d{9}"),
    re.compile(r"\d{17}[\dXx]"),
    re.compile(r"\d{16,19}"),
]
# 一次性事件：「近/相对时间 + 事件名」才算；避免误杀「常去北京」这类稳定偏好
_TIME_MARKERS = (
    "今天", "明天", "后天", "大后天", "下周", "本周", "这周", "下周",
    "周一", "周二", "周三", "周四", "周五", "周六", "周日",
    "星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日",
)
_TIME_RE = re.compile(r"\d{1,2}点|凌晨|早上|上午|中午|下午|晚上|夜里|傍晚")
_EVENT_WORDS = (
    "开会", "会议", "约会", "赴约", "上课", "考试", "答辩", "聚会", "聚餐",
    "出发", "到家", "见面", "拜访", "去医院", "看病",
)


def _looks_sensitive(*texts: str) -> bool:
    blob = "".join(t or "" for t in texts)
    return any(rx.search(blob) for rx in _SENSITIVE_RES)


def _looks_oneoff(*texts: str) -> bool:
    blob = "".join(t or "" for t in texts)
    has_time = any(m in blob for m in _TIME_MARKERS) or bool(_TIME_RE.search(blob))
    has_event = any(w in blob for w in _EVENT_WORDS)
    return has_time and has_event


def _grams(s: str) -> set[str]:
    """字符串的 2-gram 集合（中文按字）；长度不足 2 返回空集。
    与 reader 内同名函数保持一致，但此处不 import reader 以避免循环依赖。"""
    s = s or ""
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) >= 2 else set()


def _mentions(text: str, value: str) -> bool:
    """判断 value 是否被 text 提及：子串命中，或共享任意 2-gram。
    用 2-gram 而非纯子串，是为了兼容「半盒牛奶」(用户) vs「牛奶半盒」(抽取值) 这类语序差。"""
    text = text or ""
    value = (value or "").strip()
    if not value:
        return False
    if value in text:
        return True
    vg = _grams(value)
    return bool(vg) and bool(vg & _grams(text))


def _build_messages(query: str, final_answer: str):
    sys_content = load_prompt("memory") + schema_hint(MemoryWrite)
    human = (
        f"【用户本轮提问】\n{query}\n\n"
        f"【本轮最终答案】\n{final_answer}\n\n"
        "请只抽取能跨对话复用的稳定信息，输出 JSON。"
    )
    return [SystemMessage(content=sys_content), HumanMessage(content=human)]


def extract_and_write(query: str, final_answer: str, scenes: list[str] | None = None) -> dict:
    """调一次结构化模型抽取记忆并写库；失败只告警。
    返回 {"user": n, "answer": n} 表示本轮实际写入的 fact 来源分布（用于日志/演示）。"""
    counts = {"user": 0, "answer": 0}
    try:
        db.init_db()
        llm = get_structured_llm(MemoryWrite, temperature=0)
        mw: MemoryWrite = take_parsed(llm.invoke(_build_messages(query, final_answer or "")))

        for p in mw.profile_updates or []:
            if not p.key or not p.value:
                continue
            # 用户否定/更正旧偏好 → 作废，不再重复写旧值
            if p.value.strip() == "__CLEARED__":
                db.deactivate_profile(p.key.strip())
                continue
            if _looks_sensitive(p.key, p.value) or _looks_oneoff(p.key, p.value):
                continue
            db.upsert_profile(p.key.strip(), p.value.strip())

        for f in mw.fact_updates or []:
            if not f.subject or not f.attr or not f.value:
                continue
            # 用户否定/更正旧事实（如「冰箱没牛奶了」）→ 作废
            if f.value.strip() == "__CLEARED__":
                db.deactivate_fact(f.subject.strip(), f.attr.strip())
                continue
            blob = (f.subject, f.attr, f.value)
            if _looks_sensitive(*blob) or _looks_oneoff(*blob):
                continue
            subject, attr, value = f.subject.strip(), f.attr.strip(), f.value.strip()
            conf = f.confidence if isinstance(f.confidence, (int, float)) else 0.0

            # 来源分离：依据该表述出现在哪一段文本。
            in_user = _mentions(query, value) or _mentions(query, subject)
            in_answer = _mentions(final_answer, value) or _mentions(final_answer, subject)

            if in_user and in_answer:
                source = "user"
                conf = min(float(conf) + 0.1, 1.0)  # 用户原话 + 答案印证 → 置信度 +0.1
            elif in_user:
                source = "user"
            else:
                # 仅出现在最终答案里 → 模型自己编的，存着但不生效（active=0）
                source = "answer"

            active = (source == "user") and (conf >= 0.6)

            # 自噬防护：若该 (subject, attr) 已存在 source='user' 的生效事实，而本轮只是
            # 在答案里被复述（answer-only），则不降级、不覆盖原用户事实。
            if source == "answer":
                existing = db.get_fact(subject, attr)
                if existing and existing.get("source") == "user":
                    continue

            activated_at = db._now() if active else None
            db.upsert_fact(subject, attr, value, float(conf), active,
                           source=source, activated_at=activated_at)
            counts[source] += 1

        scenes_str = ",".join(sorted(set(s or "" for s in (scenes or []) if s)))
        db.insert_episode(query or "", scenes_str, (mw.episode_summary or "").strip(), adopted=True)
    except Exception as e:  # noqa: BLE001 —— 记忆写入失败必须吞掉，不能拖垮主链路
        logger.warning("[memory] write failed: %s", e)
        return {"user": 0, "answer": 0}
    logger.info("[memory] 写入 user=%d answer=%d", counts["user"], counts["answer"])
    return counts
