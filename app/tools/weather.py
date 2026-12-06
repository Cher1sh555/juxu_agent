"""天气工具：Open-Meteo（免 key），纯标准库 urllib，供 pack 节点自调用。

- 地理编码 + 逐日预报，HTTP 调用统一 timeout=8。
- 内存缓存 TTL 30 分钟；磁盘缓存 data/cache/weather TTL 6 小时（命中打 cached=True）。
- 网络失败时依次降级：过期磁盘缓存（cached=True, stale=True）→ 离线兜底数据
  data/fixtures/weather_fallback.json（offline=True）→ 抛 WeatherError。
- 任何失败（城市查不到 / 超时 / 非 JSON / 数据为空）抛 WeatherError，由调用方降级。
- 每次调用写一行日志到 logs/agent.log：
    命中缓存 → [tool] weather city=成都 range=11-30~12-02 cached=True
    真实请求 → [tool] weather city=成都 range=11-30~12-02 ok=True 用时=0.42s
"""
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

logger = logging.getLogger("juxu")

_ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = _ROOT / "data" / "cache" / "weather"
FIXTURE_PATH = _ROOT / "data" / "fixtures" / "weather_fallback.json"

# 每次 HTTP 调用的超时（需求：registry 上加 timeout=8 → 这里统一为 8 秒）
_TIMEOUT = 8
# 内存缓存 TTL：30 分钟
_CACHE_TTL = 1800
# 磁盘缓存 TTL：6 小时（进程重启后仍可复用，减少演示时断网等待）
_DISK_TTL = 6 * 3600

# key: (city, start_iso, end_iso) -> {"data": <get_weather 结果>, "ts": <写入时间戳>}
_cache: dict[tuple, dict] = {}

# WMO weather code → 中文描述。
# 口径覆盖需求：0 晴 / 1-3 多云 / 45,48 雾 / 51-57 毛毛雨 / 61-67 雨 /
# 71-77 雪 / 80-82 阵雨 / 85-86 阵雪 / 95-99 雷暴；
# 其中 61-67 / 71-77 等按 Open-Meteo 官方分级细化为小/中/大，更贴合"小雨"这类表达。
_WMO_DESC = {
    0: "晴",
    1: "多云", 2: "多云", 3: "多云",
    45: "雾", 48: "雾",
    51: "毛毛雨", 53: "毛毛雨", 55: "毛毛雨", 56: "毛毛雨", 57: "毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨", 66: "冻雨", 67: "冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "雪",
    80: "阵雨", 81: "阵雨", 82: "阵雨",
    85: "阵雪", 86: "阵雪",
    95: "雷暴", 96: "雷暴", 99: "雷暴",
}


class WeatherError(Exception):
    """天气查询失败：城市查不到 / 网络异常 / 超时 / 响应非 JSON / 数据为空。"""


def code_to_desc(code) -> str:
    try:
        c = int(code)
    except (TypeError, ValueError):
        return "未知"
    return _WMO_DESC.get(c, "未知")


def _mmdd(d: date) -> str:
    return f"{d.month:02d}-{d.day:02d}"


def _http_get_json(url: str) -> dict:
    """GET 一个 URL 并解析 JSON；任何失败都抛 WeatherError（含超时）。"""
    try:
        with urllib.request.urlopen(url, timeout=_TIMEOUT) as resp:
            raw = resp.read()
    except Exception as e:  # noqa: BLE001 —— 超时/连接/DNS 全部归为天气失败
        raise WeatherError(f"请求失败: {type(e).__name__}: {e}") from e
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as e:  # noqa: BLE001 —— 空体/非 JSON 归为失败
        raise WeatherError(f"响应非 JSON: {type(e).__name__}") from e


def geocode(city: str) -> Optional[dict]:
    """地理编码：返回 {"name","lat","lon","timezone"}；查不到或失败返回 None。"""
    if not city:
        return None
    q = urllib.parse.urlencode(
        {"name": city, "count": 1, "language": "zh", "format": "json"}
    )
    url = f"https://geocoding-api.open-meteo.com/v1/search?{q}"
    try:
        data = _http_get_json(url)
    except WeatherError:
        return None
    results = data.get("results") if isinstance(data, dict) else None
    if not results:
        return None
    r = results[0]
    return {
        "name": r.get("name", city),
        "lat": r.get("latitude"),
        "lon": r.get("longitude"),
        "timezone": r.get("timezone", "Asia/Shanghai"),
    }


def _build_summary(days: list[dict]) -> str:
    parts = []
    for d in days:
        # date 是 "2026-11-30"，截成 "11-30"
        ds = d["date"][5:] if isinstance(d.get("date"), str) and len(d["date"]) >= 10 else str(d.get("date"))
        parts.append(f"{ds} {d['desc']} {d['tmin']}~{d['tmax']}℃、降水 {d['rain_prob']}%")
    return "；".join(parts)


def _disk_path(city: str, start: date, end: date) -> Path:
    safe = city.replace("/", "_").replace("\\", "_").replace(":", "_")
    return CACHE_DIR / f"{safe}_{start.isoformat()}_{end.isoformat()}.json"


def _read_disk(path: Path) -> Optional[dict]:
    """读磁盘缓存；文件不存在或损坏返回 None（绝不影响主流程）。"""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    return raw if isinstance(raw, dict) else None


def _write_disk(path: Path, data: dict) -> None:
    """写磁盘缓存；失败只记日志（只读目录/权限问题不拖垮打包）。"""
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"data": data, "ts": time.time()}, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:  # noqa: BLE001
        logger.warning("[tool] weather 磁盘缓存写入失败 path=%s", path, exc_info=True)


def _load_fixture(city: str) -> Optional[dict]:
    """读离线兜底数据（杭州/北京/西安 各 3 天）；没有该城市返回 None。"""
    try:
        raw = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(raw, dict):
        return None
    item = raw.get(city) or raw.get(city.rstrip("市"))
    return item if isinstance(item, dict) and item.get("days") else None


def get_weather(city: str, start: date, end: date) -> dict:
    """查 city 在 [start, end] 的逐日预报。

    返回:
      {"city","range":[start_iso,end_iso],
       "days":[{"date","code","desc","tmax","tmin","rain_prob"}],
       "summary":"11-30 小雨 12~18℃、降水 70%；12-01 多云 ..."}
    失败抛 WeatherError。30 分钟内同 (city, start, end) 命中缓存直接返回。
    """
    if not city or start is None or end is None or end < start:
        raise WeatherError("参数无效")

    key = (city, start.isoformat(), end.isoformat())
    now = time.time()
    cached = _cache.get(key)
    if cached and (now - cached["ts"]) < _CACHE_TTL:
        logger.info("[tool] weather city=%s range=%s~%s cached=True",
                    city, _mmdd(start), _mmdd(end))
        return {**cached["data"], "cached": True}   # 命中缓存：打 cached 标记，供评测区分

    # 磁盘缓存：6 小时内新鲜则直接用（进程重启后仍生效）
    disk_path = _disk_path(city, start, end)
    disk = _read_disk(disk_path)
    if disk and isinstance(disk.get("data"), dict) and \
            (now - float(disk.get("ts") or 0)) < _DISK_TTL:
        data = disk["data"]
        _cache[key] = {"data": data, "ts": now}
        logger.info("[tool] weather city=%s range=%s~%s cached=True(disk)",
                    city, _mmdd(start), _mmdd(end))
        return {**data, "cached": True}

    t0 = time.time()
    ok = False
    try:
        geo = geocode(city)
        if not geo or geo.get("lat") is None or geo.get("lon") is None:
            raise WeatherError("城市未找到")
        params = {
            "latitude": geo["lat"],
            "longitude": geo["lon"],
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "Asia/Shanghai",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
        }
        url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(params)
        data = _http_get_json(url)
        daily = data.get("daily") if isinstance(data, dict) else None
        times = daily.get("time") if isinstance(daily, dict) else None
        if not daily or not times:
            raise WeatherError("预报数据为空")

        codes = daily.get("weather_code") or []
        tmax = daily.get("temperature_2m_max") or []
        tmin = daily.get("temperature_2m_min") or []
        probs = daily.get("precipitation_probability_max") or []

        def _at(lst, i):
            return lst[i] if i < len(lst) else None

        days = []
        for i, ds in enumerate(times):
            code = _at(codes, i)
            days.append({
                "date": ds,
                "code": code,
                "desc": code_to_desc(code),
                "tmax": _at(tmax, i),
                "tmin": _at(tmin, i),
                "rain_prob": _at(probs, i),
            })

        result = {
            "city": geo["name"],
            "range": [start.isoformat(), end.isoformat()],
            "days": days,
            "summary": _build_summary(days),
            "cached": False,
        }
        ok = True
        _cache[key] = {"data": result, "ts": time.time()}
        _write_disk(disk_path, result)
        return result
    except Exception as e:  # noqa: BLE001 —— 网络/解析失败统一走离线降级
        # 1) 过期磁盘缓存：有就按历史数据返回（标记 stale）
        if disk and isinstance(disk.get("data"), dict):
            logger.warning("[tool] weather city=%s 网络失败，使用过期磁盘缓存", city, exc_info=True)
            return {**disk["data"], "cached": True, "stale": True}
        # 2) 离线兜底数据（杭州/北京/西安）—— 诚实优先：数值是示例，非真实预报
        fixture = _load_fixture(city)
        if fixture:
            # 按请求区间重写日期（第 i 天 = start + i 天），不把 fixture 里的 11-30 冒充成 12-07
            span = (end - start).days + 1
            raw_days = list(fixture["days"])[:max(span, 1)]
            days = []
            for i, d in enumerate(raw_days):
                nd = dict(d)
                nd["date"] = (start + timedelta(days=i)).isoformat()
                days.append(nd)
            logger.warning("[tool] weather city=%s 网络失败，使用离线示例数据（非真实预报）",
                           city, exc_info=True)
            return {
                "city": fixture.get("city", city),
                "range": [start.isoformat(), end.isoformat()],
                "days": days,
                "summary": _build_summary(days),
                "cached": False,
                "offline": True,
                "synthetic": True,
            }
        # 3) 都没有：保持原有失败语义
        if isinstance(e, WeatherError):
            raise
        raise WeatherError(f"{type(e).__name__}: {e}") from e
    finally:
        elapsed = round(time.time() - t0, 2)
        logger.info("[tool] weather city=%s range=%s~%s ok=%s 用时=%ss",
                    city, _mmdd(start), _mmdd(end), ok, elapsed)


def _clear_cache() -> None:
    """测试用：清空内存缓存与磁盘缓存（保证用例间互不污染）。"""
    _cache.clear()
    try:
        for p in CACHE_DIR.glob("*.json"):
            p.unlink()
    except OSError:
        pass
