"""天气工具 + pack 节点自调用：全部 monkeypatch，不打真网络。"""
import json
import socket
from datetime import date

from app.graph.nodes import pack
from app.graph.nodes.merge import merge_node
from app.schemas.scenes import PackPlan
from app.tools import weather


class _FakeResp:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _urlopen_factory(geo, fc):
    """按 URL 分流：geocoding 返回 geo，forecast 返回 fc。"""

    def _urlopen(url, timeout=None):
        if "geocoding-api" in url:
            return _FakeResp(geo)
        return _FakeResp(fc)

    return _urlopen


_HANGZHOU_GEO = {
    "results": [
        {"name": "杭州", "latitude": 30.2741, "longitude": 120.1551, "timezone": "Asia/Shanghai"}
    ]
}


# ---------- 1) 固定 JSON → 结构正确、desc 映射正确 ----------
def test_get_weather_structure_and_desc(monkeypatch):
    weather._clear_cache()
    fc = {
        "daily": {
            "time": ["2026-11-30", "2026-12-01"],
            "weather_code": [61, 3],
            "temperature_2m_max": [18, 20],
            "temperature_2m_min": [12, 13],
            "precipitation_probability_max": [70, 30],
        }
    }
    monkeypatch.setattr(weather.urllib.request, "urlopen", _urlopen_factory(_HANGZHOU_GEO, fc))

    w = weather.get_weather("杭州", date(2026, 11, 30), date(2026, 12, 1))

    assert w["city"] == "杭州"
    assert w["range"] == ["2026-11-30", "2026-12-01"]
    assert len(w["days"]) == 2
    assert w["days"][0]["code"] == 61 and w["days"][0]["desc"] == "小雨"
    assert w["days"][1]["code"] == 3 and w["days"][1]["desc"] == "多云"
    assert w["days"][0]["tmax"] == 18 and w["days"][0]["rain_prob"] == 70
    assert "11-30 小雨" in w["summary"]
    assert "降水 70%" in w["summary"]
    assert "12-01 多云" in w["summary"]


# ---------- 2) 城市查不到 → geocode 返回 None，pack 走 error 分支 ----------
def test_city_not_found_pack_uses_error(monkeypatch):
    weather._clear_cache()
    monkeypatch.setattr(
        weather.urllib.request, "urlopen",
        lambda url, timeout=None: _FakeResp({"results": []}),
    )
    captured = {}

    def fake_run(scene, schema, need, **kw):
        captured["need"] = need
        return PackPlan(items=[], reminders=[], weather_note="")

    monkeypatch.setattr(pack, "run_scene_llm", fake_run)

    state = {
        "query": "去杭州出差",
        "slots": {},
        "inputs": {"destination": "杭州", "departure_date": "2026-11-30"},
    }
    out = pack.pack_node(state)

    assert captured["need"]["weather"] == {"error": "天气查询未成功，按通用标准准备"}
    assert out["task_results"][0]["data"]["weather_info"]["error"]


# ---------- 3) 超时抛异常 → pack 不崩，need.weather 含 error ----------
def test_timeout_pack_does_not_crash(monkeypatch):
    weather._clear_cache()

    def boom(url, timeout=None):
        raise socket.timeout("timed out")

    monkeypatch.setattr(weather.urllib.request, "urlopen", boom)
    captured = {}

    def fake_run(scene, schema, need, **kw):
        captured["need"] = need
        return PackPlan(items=[], reminders=[], weather_note="")

    monkeypatch.setattr(pack, "run_scene_llm", fake_run)

    state = {
        "query": "去杭州出差",
        "slots": {},
        "inputs": {"destination": "杭州", "departure_date": "2026-11-30"},
    }
    out = pack.pack_node(state)  # 不抛

    assert captured["need"]["weather"].get("error")
    assert out["task_results"][0]["data"]["weather_info"].get("error")


# ---------- 4) 命中缓存 → 第二次不发起请求（计数器断言） ----------
def test_cache_second_call_no_request(monkeypatch):
    weather._clear_cache()
    calls = {"n": 0}
    fc = {
        "daily": {
            "time": ["2026-11-30"],
            "weather_code": [0],
            "temperature_2m_max": [20],
            "temperature_2m_min": [10],
            "precipitation_probability_max": [0],
        }
    }

    def counting(url, timeout=None):
        calls["n"] += 1
        return _FakeResp(_HANGZHOU_GEO) if "geocoding-api" in url else _FakeResp(fc)

    monkeypatch.setattr(weather.urllib.request, "urlopen", counting)

    first = weather.get_weather("杭州", date(2026, 11, 30), date(2026, 11, 30))
    second = weather.get_weather("杭州", date(2026, 11, 30), date(2026, 11, 30))

    # 第一次发起 geocode + forecast 共 2 次；第二次命中缓存，0 次新请求
    assert calls["n"] == 2
    # 命中缓存返回与首次相同的数据，仅多一个 cached=True 标记（首次真实请求为 False）
    assert first.get("cached") is False
    assert second == {**first, "cached": True}


# ---------- 5) pack 端到端：假模型 + 真 weather（monkeypatch 数据）→ 答案含具体天气词 ----------
def test_pack_e2e_weather_appears_in_answer(monkeypatch):
    weather._clear_cache()
    # 固定"今天"，让"下周一"稳定解析为 2026-11-30
    monkeypatch.setattr(pack, "today_date", lambda: date(2026, 11, 26))

    fc = {
        "daily": {
            "time": ["2026-11-30", "2026-12-01"],
            "weather_code": [61, 3],
            "temperature_2m_max": [18, 20],
            "temperature_2m_min": [12, 13],
            "precipitation_probability_max": [70, 30],
        }
    }
    monkeypatch.setattr(weather.urllib.request, "urlopen", _urlopen_factory(_HANGZHOU_GEO, fc))

    def fake_run(scene, schema, need, **kw):
        # 假模型：照抄天气里的降雨概率到最易忘，验证 need.weather 确实喂到了模型
        rain = need.get("weather", {}).get("days", [{}])[0].get("rain_prob")
        return PackPlan(
            items=[{"category": "证件", "items": ["身份证"]}],
            reminders=[f"降雨概率 {rain}%，带折叠伞"],
            weather_note="",
        )

    monkeypatch.setattr(pack, "run_scene_llm", fake_run)

    state = {
        "query": "下周一去杭州出差两天，帮我准备行李",
        "slots": {},
        "inputs": {"destination": "杭州", "departure_date": "下周一", "days": 2, "trip_type": "出差"},
    }
    out = pack.pack_node(state)
    data = out["task_results"][0]["data"]

    # need.weather 正确：range = 11-30 ~ 12-01（两天）
    assert data["weather_info"]["range"] == ["2026-11-30", "2026-12-01"]
    assert data["weather_info"]["days"][0]["desc"] == "小雨"

    # 合并渲染：pack 小节末尾出现 🌦 行，且含具体天气词
    merged = merge_node({
        "task_results": out["task_results"],
        "plan": {"tasks": [{"id": "t1", "scene": "pack"}]},
    })["final_answer"]
    assert "🌦 已查天气" in merged
    assert "小雨" in merged
    assert "降水 70%" in merged
    assert "降雨概率 70%，带折叠伞" in merged  # 模型引用了具体天气


# ---------- 附加：无目的地 / 无日期 → 不调用，need.weather = None ----------
def test_no_destination_or_no_date_skips_weather(monkeypatch):
    weather._clear_cache()
    calls = {"n": 0}

    def counting(url, timeout=None):
        calls["n"] += 1
        return _FakeResp(_HANGZHOU_GEO)

    monkeypatch.setattr(weather.urllib.request, "urlopen", counting)
    captured = {}
    monkeypatch.setattr(pack, "run_scene_llm",
                        lambda scene, schema, need, **kw: (captured.__setitem__("need", need)
                                                           or PackPlan(items=[], reminders=[])))

    # 无目的地
    pack.pack_node({"query": "帮我打包", "slots": {}, "inputs": {}})
    assert captured["need"]["weather"] is None

    # 有目的地但无日期（原句不含任何日期锚点）
    pack.pack_node({"query": "去杭州出差", "slots": {},
                    "inputs": {"destination": "杭州"}})
    assert captured["need"]["weather"] is None
    assert calls["n"] == 0  # 全程没发起过天气请求


# ---------- P0-2 天气失败时答案仍必须含目的地（不丢关键信息） ----------
def test_weather_error_answer_still_contains_destination(monkeypatch):
    weather._clear_cache()

    def boom(url, timeout=None):
        raise RuntimeError("weather service down")

    monkeypatch.setattr(weather.urllib.request, "urlopen", boom)

    def fake_run(scene, schema, need, **kw):
        # 模拟遵循 pack.md 的模型：天气失败仍把目的地 / 出发日期原词写进清单
        dest = need.get("destination") or "未知"
        return PackPlan(
            items=[{"category": "证件", "items": ["身份证"]},
                   {"category": "电子", "items": ["充电器"]}],
            reminders=[f"去{dest}", "11-30 出发"],
            weather_note="天气暂未获取，按通用标准准备",
        )

    monkeypatch.setattr(pack, "run_scene_llm", fake_run)

    state = {
        "query": "去北京出差",
        "slots": {},
        "inputs": {"destination": "北京", "departure_date": "2026-11-30",
                   "days": 2, "trip_type": "出差"},
    }
    out = pack.pack_node(state)

    # 天气确实走了 error 分支
    assert out["task_results"][0]["data"]["weather_info"].get("error")
    # 合并渲染后答案里仍含目的地（不丢关键信息）
    merged = merge_node({
        "task_results": out["task_results"],
        "plan": {"tasks": [{"id": "t1", "scene": "pack"}]},
    })["final_answer"]
    assert "北京" in merged
