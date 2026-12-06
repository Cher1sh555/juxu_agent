"""插件2：出行行李打包清单。"""
import logging
import time
from datetime import timedelta

from app.graph.nodes._common import collect_upstream, pack_result, run_scene_llm
from app.graph.nodes.query_dates import resolve_query_anchors
from app.graph.state import JuxuState
from app.memory.reader import load_context, travel_profile
from app.schemas.scenes import PackPlan
from app.timectx import parse_slot_date, today_date
from app.tools.weather import get_weather

logger = logging.getLogger("juxu")


def _resolve_departure(query: str, inputs: dict, today) :
    """从 planner inputs 或用户原句解析出绝对出发日期；解析不到返回 None。

    优先级：inputs.departure_date 若是绝对日期（2026-12-02 / 12-02）→ 直接用；
    否则用 resolve_query_anchors 从原句里找第一个「具体某一天」锚点（下周一 / 明天…）。
    """
    dep = (inputs or {}).get("departure_date") or ""
    d = parse_slot_date(dep)
    if d is not None:
        return d
    anchors = resolve_query_anchors(query or "", today)
    date_anchors = [a for a in anchors if a.kind == "date"]
    return date_anchors[0].date if date_anchors else None


def _fetch_weather(destination: str, departure, days) -> dict:
    """查天气：成功返回 get_weather 结果；失败重试 1 次（间隔 0.5s），仍失败返回 error dict（不崩）。"""
    n = days if isinstance(days, int) and days > 0 else 1
    end = departure + timedelta(days=n - 1)
    for attempt in range(2):
        try:
            return get_weather(destination, departure, end)
        except Exception:  # noqa: BLE001 —— 天气失败必须降级，不能拖垮打包
            if attempt == 0:
                time.sleep(0.5)
                continue
            logger.exception("天气查询失败 city=%s（重试后仍失败）", destination)
            return {"error": "天气查询未成功，按通用标准准备"}
    return {"error": "天气查询未成功，按通用标准准备"}


def pack_node(state: JuxuState) -> dict:
    slots = state.get("slots") or {}
    inputs = state.get("inputs") or {}
    query = state["query"]

    destination = slots.get("destination") or inputs.get("destination")
    days = slots.get("days") or inputs.get("days") or 1

    # 在 build_scene_messages（run_scene_llm 内部）之前查天气，把结果喂给模型。
    # - 有 destination 且能解析出绝对出发日期 → 查 range=[出发日, 出发日+days-1]
    # - 失败/超时/查不到城市 → error dict
    # - 无 destination 或无日期 → 不调用，weather=None
    weather_payload = None
    departure = None  # 无 destination 或解析不到日期时保持 None，供下方 resolved_departure 输出
    if destination:
        departure = _resolve_departure(query, inputs, today_date())
        if departure is not None:
            weather_payload = _fetch_weather(destination, departure, days)

    need = {
        "destination": destination,
        "days": days,
        "trip_type": slots.get("trip_type") or inputs.get("trip_type") or "其他",
        "weather": weather_payload,
        "raw_query": query,
    }
    need["upstream"] = collect_upstream(state)  # 上游任务产物按 task id 注入
    # 长期画像里的家所在城市 / 座位偏好等出行默认值（读取失败时为空 dict，不影响主链路）
    ctx = load_context(query)
    need["profile"] = travel_profile((ctx or {}).get("profile") or {})
    # 与 query 相关或 source='user' 的 top5 事实（结构 [{subject,attr,value}]），
    # 供 pack.md 把「行程目的地 / 家在某市 / 常坐靠窗」等作为默认值；读取失败时为空列表
    need["facts"] = (ctx or {}).get("facts", [])

    plan: PackPlan = run_scene_llm(
        scene="pack",
        schema=PackPlan,
        need=need,
        rag_query="行李清单 出行打包 遗忘 证件 天气",
        temperature=0.3,
        events=state.get("events"),
        task_id=state.get("task_id"),
        deadline_ts=state.get("deadline_ts"),
    )

    # 把天气结果带进返回 data，供 merge 在小节末尾渲染 🌦 行。
    out = pack_result("pack", plan)
    out["task_results"][0]["data"]["weather_info"] = weather_payload
    # 代码算出的绝对出发日期（ISO），供评测判定改期是否真的生效，也便于展示「日期是代码算的」
    out["task_results"][0]["data"]["resolved_departure"] = departure.isoformat() if departure else None
    return out
