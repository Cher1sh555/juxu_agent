"""逐条真调 agent.invoke，按 rules.py 判分，输出 reports/eval_report.md。

用法：
  python scripts/eval/run_eval.py                  # 跑全部 30 条
  python scripts/eval/run_eval.py --limit 3        # 只跑前 3 条（调试）
  python scripts/eval/run_eval.py --id s10         # 单条复跑
  python scripts/eval/run_eval.py --id s10 --id s18
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

# 让脚本无论从哪层 cwd 启动都能 import app
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app  # noqa: F401  —— 触发 setup_logging
from app.config import settings
from app.graph.builder import agent
from app.memory.db import clear_all, count_turns, load_last_plan, save_turn
from app.memory.writer import extract_and_write
from app.timectx import real_today_date, today_date, today_is_frozen
from scripts.eval.rules import score_case
from scripts.eval.selftest import run_detector_selftest


def _install_eval_fake_model():
    """离线确定性假模型：覆盖 planner / meal / pack / memory，验证多轮记忆接线。

    仅在未配置 LLM_API_KEY（或显式 --fake）时启用。结果不代表真实模型效果，
    只证明：多轮 harness 顺序 invoke、每条用例前清记忆、记忆写入后下一轮可读、
    记忆复用指标正常计算。
    """
    import json as _json

    from app.graph import planner
    from app.graph.nodes import _common, pack
    from app.memory import writer
    from app.schemas.memory import FactUpdate, MemoryWrite, ProfileUpdate
    from app.schemas.plan import Task, TaskPlan
    from app.schemas.scenes import MealPlan, PackPlan

    _CITIES = ["杭州", "西安", "北京", "上海", "广州", "深圳", "成都", "重庆"]

    def _text(messages):
        return "\n".join(str(getattr(m, "content", "")) for m in (messages or []))

    def _human(messages):
        """最后一条 HumanMessage 内容：只看用户本轮输入/问答，不看系统提示词。"""
        if not messages:
            return ""
        return str(getattr(messages[-1], "content", "") or "")

    def _city_in(text):
        return next((c for c in _CITIES if c in text), "")

    def _is_pack(text):
        return any(k in text for k in ["出差", "天气", "打包", "行李", "旅行", "旅游"])

    def _extract_memory(messages):
        # 只从用户提问+最终答案里抽，避免把 memory.md 提示词里的示例（香菜/牛奶）误抽
        text = _human(messages)
        profiles, facts = [], []
        if "香菜" in text:
            profiles.append(ProfileUpdate(key="忌口", value="香菜"))
        if "牛奶" in text:
            facts.append(FactUpdate(subject="冰箱", attr="余量", value="牛奶半盒", confidence=0.9))
        c = _city_in(text)
        if c and any(k in text for k in ["出差", "去", "到", "旅行", "旅游"]):
            facts.append(FactUpdate(subject="行程", attr="目的地", value=c, confidence=0.9))
        return MemoryWrite(
            profile_updates=profiles, fact_updates=facts,
            episode_summary="记忆已更新" if (profiles or facts) else "",
        )

    def _plan(messages):
        human = _human(messages)          # 场景判定只看用户本轮输入
        full = _text(messages)            # 食材/城市可参考系统注入的记忆 note
        if _is_pack(human):
            dest = _city_in(human) or _city_in(full) or "未知"
            scene, inputs = "pack", {"destination": dest, "days": 2, "trip_type": "出差"}
        else:
            scene = "meal"
            ingredients = ["牛奶"] if "牛奶" in full else []
            inputs = {"ingredients": ingredients, "people": 2, "days": 1}
        return TaskPlan(user_goal="规划", tasks=[
            Task(id="t1", scene=scene, depends_on=[], inputs=inputs, reason="单任务"),
        ])

    def _parse_need(text):
        if "【结构化需求】" not in text:
            return {}
        try:
            return _json.loads(text.rsplit("【结构化需求】", 1)[1])
        except Exception:  # noqa: BLE001
            return {}

    def _meal(messages):
        need = _parse_need(_text(messages))
        avoid = (need.get("profile") or {}).get("忌口", "")
        ingredients = list(need.get("existing_ingredients") or [])
        if not any("牛奶" in str(i) for i in ingredients):
            ingredients.append("牛奶")
        return MealPlan(
            recipes=[{"name": "牛奶炖蛋", "minutes": 15,
                      "use_ingredients": ["牛奶", "鸡蛋"],
                      "steps": ["鸡蛋打散", "倒入牛奶搅匀", "上锅蒸 10 分钟"]}],
            shopping_list=[], expire_priority=ingredients,
            note=f"已避开忌口：{avoid}" if avoid else "",
        )

    def _pack(messages):
        need = _parse_need(_text(messages))
        dest = need.get("destination") or _city_in(_text(messages)) or "目的地"
        return PackPlan(
            items=[{"category": "证件", "items": ["身份证"]},
                   {"category": "电子", "items": ["充电器"]}],
            reminders=["提前值机"],
            weather_note=f"{dest}近期多雨，建议带伞、穿防水鞋",
        )

    class _Fake:
        def __init__(self, schema, temperature=0.0):
            self.schema = schema

        def invoke(self, messages):
            if self.schema is MemoryWrite:
                return _extract_memory(messages)
            if self.schema is MealPlan:
                return _meal(messages)
            if self.schema is PackPlan:
                return _pack(messages)
            if self.schema is TaskPlan:
                return _plan(messages)
            return self.schema.model_validate({})

    def _get(schema, temperature=0.0):
        return _Fake(schema, temperature)

    planner.get_structured_llm = _get
    _common.get_structured_llm = _get
    writer.get_structured_llm = _get
    pack.get_weather = lambda *a, **k: {"temperature": 22, "condition": "多云", "forecast": []}

CASES_PATH = Path(__file__).resolve().parent / "cases.jsonl"
REPORT_PATH = ROOT / "reports" / "eval_report.md"
MUTATION_REPORT = ROOT / "reports" / "mutation_report.md"


def _mutation_summary() -> str | None:
    """读取突变自检报告里的「判别力 …」一行，供评测报表首部引用；未生成返回 None。"""
    try:
        text = MUTATION_REPORT.read_text(encoding="utf-8")
    except OSError:
        return None
    for ln in text.splitlines():
        if "判别力" in ln:
            return ln.strip().lstrip("- ").strip()
    return None


def _mutation_case_count() -> int | None:
    """读取突变报告里的「用例数：N」（mutate 覆盖的用例总数）；未生成返回 None。"""
    try:
        text = MUTATION_REPORT.read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r"用例数[：:]\s*(\d+)", text)
    return int(m.group(1)) if m else None


def _mutation_numbers(n: int | None = None) -> tuple[int, int] | None:
    """从突变报告里解析 (判红的变体数, 变体总数)。

    传入本次条数 n 时做时效校验：报告里的「用例数」与本次不一致 → 返回 None（已过期）。
    """
    m = re.search(r"判别力\s*(\d+)\s*/\s*(\d+)", _mutation_summary() or "")
    if not m:
        return None
    if n is not None:
        cn = _mutation_case_count()
        if cn is not None and cn != n:
            return None
    return (int(m.group(1)), int(m.group(2)))


def _mutation_kind_counts() -> dict[str, tuple[int, int]] | None:
    """从突变报告「## 明细」表统计 M1/M2/M3 的 (检出数, 参与数)；无报告返回 None。"""
    try:
        text = MUTATION_REPORT.read_text(encoding="utf-8")
    except OSError:
        return None
    counts = {k: [0, 0] for k in ("M1", "M2", "M3")}
    for ln in text.splitlines():
        if not ln.startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) < 4 or cells[0] in ("ID", "") or set(cells[0]) <= {"-"}:
            continue
        for k, cell in zip(("M1", "M2", "M3"), cells[1:4]):
            if cell in ("✅", "❌"):
                counts[k][1] += 1
                counts[k][0] += cell == "✅"
    if not any(v[1] for v in counts.values()):
        return None
    return {k: (int(v[0]), v[1]) for k, v in counts.items()}


def _load_dump(dump_dir: Path, case_id: str):
    """读取 --dump 落盘的 result；不存在返回 None（由 score_case 判失败）。"""
    path = dump_dir / f"{case_id}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _load_timings(dump_dir: Path) -> dict[str, float]:
    """读取 --dump 的耗时侧车 _timings.json；缺失返回空 dict（from-dump 耗时按 0）。"""
    path = dump_dir / "_timings.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): float(v) for k, v in data.items()} if isinstance(data, dict) else {}


def _round_dump_dirs(dump_dir: Path) -> list[Path]:
    """返回 --dump 落盘的各轮原始结果目录（_rounds/r1、r2…）；旧 dump 无此结构返回空。

    每轮独立保存 agent 原始返回，--from-dump 才能重建「两轮最低 / 轮间翻转」；
    根目录仍保留最后一轮，供 mutate 使用，保证报表与突变同源。
    """
    base = dump_dir / "_rounds"
    if not base.is_dir():
        return []
    dirs = [p for p in base.iterdir() if p.is_dir() and re.fullmatch(r"r\d+", p.name)]
    return sorted(dirs, key=lambda p: int(p.name[1:]))


def load_cases(path: Path) -> list[dict]:
    cases = []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                cases.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise SystemExit(f"cases.jsonl 第 {i} 行 JSON 非法: {e}")
    return cases


def percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    k = (len(s) - 1) * p / 100.0
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    if lo == hi:
        return s[lo]
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def _mark(ok: bool) -> str:
    return "✅" if ok else "❌"


def _tool_mark(status: str) -> str:
    return {"ok": "✅", "cached": "💾", "offline": "📴", "failed": "❌",
            "not_called": "—", "none": ""}.get(status, status)


def _fake_dep_cell(r: dict) -> str:
    """假依赖列：未降级（失败）标 ❌N；已降级（warning，不计失败）标 ✅降N。"""
    remaining = r.get("fake_dep", 0) or 0
    degraded = r.get("fake_dep_degraded", 0) or 0
    if remaining:
        return f"❌{remaining}"
    if degraded:
        return f"✅降{degraded}"
    return "—"


def _sync_write_memory(query: str, result: dict | None) -> None:
    """评测必须同步写记忆（记忆抽取已从图中摘除），保证多轮用例下一轮读得到。"""
    try:
        scenes = sorted({
            r.get("scene")
            for r in (result or {}).get("task_results") or []
            if isinstance(r, dict) and r.get("scene")
        })
        extract_and_write(query, (result or {}).get("final_answer", ""), scenes)
    except Exception as e:  # noqa: BLE001 —— 记忆写入失败不拖垮评测主流程
        print(f"    !! 记忆写入异常（忽略）: {type(e).__name__}: {e}", flush=True)


def _invoke_with_session(query: str, session: str | None) -> dict:
    """带会话 invoke：与 /chat 同口径（载上一轮计划 + 传 session_id），让多轮继承真实生效。

    图本身不读 session_id，prev_plan 需由调用方载入（见 app/api/chat.py）。
    """
    payload: dict = {"query": query, "messages": []}
    if session:
        prev = load_last_plan(session)
        if prev:
            payload["prev_plan"] = prev
        payload["session_id"] = session
    return agent.invoke(payload)


def _save_session_turn(session: str, query: str, result: dict | None) -> None:
    """把本轮计划/答案落库到 session，供下一轮 load_last_plan 继承；失败只打印，不中断。"""
    try:
        save_turn(session, count_turns(session) + 1, query,
                  (result or {}).get("plan") or {}, (result or {}).get("final_answer", ""))
    except Exception as e:  # noqa: BLE001
        print(f"    !! 会话落库异常（忽略）: {type(e).__name__}: {e}", flush=True)


def build_report(rounds_rows: list[list[dict]], cases_by_id: dict,
                 selftest: list[dict]) -> str:
    # ---- 检测器自检（报表顶部置顶；任一失败即告警）----
    st_pass = sum(1 for s in selftest if s["passed"])
    st_total = len(selftest)
    st_ok = st_total > 0 and st_pass == st_total
    st_mark = "✅" if st_ok else "❌"

    n = len(rounds_rows[0]) if rounds_rows else 0

    def _passed(rows):
        return sum(1 for r in rows if r["pass"])

    # 明细表展示「通过率最低」的那一轮（最有信息量）；单轮时就是它自己
    worst_idx = (min(range(len(rounds_rows)), key=lambda i: _passed(rounds_rows[i]))
                 if rounds_rows else 0)
    rows = rounds_rows[worst_idx] if rounds_rows else []
    passed = _passed(rows)
    scene_avg = sum(r["scene_recall"] for r in rows) / n * 100 if n else 0
    entity_avg = sum(r["entity_recall"] for r in rows) / n * 100 if n else 0
    dag_pct = sum(1 for r in rows if r["dag_ok"]) / n * 100 if n else 0
    date_pct = sum(1 for r in rows if r["date_ok"]) / n * 100 if n else 0
    times = [r["seconds"] for r in rows]
    failed_cnt = sum(1 for r in rows if r["failed"])
    leak_cnt = sum(1 for r in rows if r["leak"])
    # 工具调用成功率：有 pack 且实际调用了天气的用例里，ok+cached 占比
    called = [r for r in rows if r["tool_status"] in ("ok", "cached", "failed")]
    tool_ok = sum(1 for r in called if r["tool_status"] in ("ok", "cached"))
    tool_rate = tool_ok / len(called) * 100 if called else 0
    fake_remaining_total = sum(r["fake_dep"] for r in rows)           # 未降级（失败）
    fake_degraded_total = sum(r.get("fake_dep_degraded", 0) for r in rows)  # 已降级（warning）
    env_total = sum(1 for r in rows if r.get("env"))                 # 天气 error 触发的环境波动
    offline_cnt = sum(1 for r in rows if r["tool_status"] == "offline")  # 离线兜底（非真实预报）
    skip_total = sum(r["timeline_skipped"] for r in rows)
    multi_rows = [r for r in rows if (cases_by_id.get(r["id"]) or {}).get("turns")]
    mr_pass = sum(1 for r in multi_rows if r.get("memory_reuse"))
    # 三个确定性质量指标（本轮仅 warning，不计入 passed）
    ref_pct = sum(1 for r in rows if r.get("ref_ok", True)) / n * 100 if n else 0
    fc_avg = sum(r.get("field_completeness", 1.0) for r in rows) / n * 100 if n else 0
    contra_cnt = sum(1 for r in rows if r.get("contradiction"))

    lines = []
    lines.append("# 评测报告")
    lines.append("")
    # 首屏只保留四行：规模 / 通过（含多轮最低）/ 冻结日期 / 检测器自检
    lines.append(f"- 规模：{n} 条")
    rate = passed / n * 100 if n else 0
    if len(rounds_rows) > 1:
        round_parts = [f"第{i + 1}轮 {_passed(r)}/{n}" for i, r in enumerate(rounds_rows)]
        min_pass = min(_passed(r) for r in rounds_rows)
        rlabel = "两轮" if len(rounds_rows) == 2 else f"{len(rounds_rows)}轮"
        lines.append(f"- 通过：{passed}/{n}（{rate:.0f}%；{rlabel}最低 {min_pass}/{n}：{'、'.join(round_parts)}）")
    else:
        lines.append(f"- 通过：{passed}/{n}（{rate:.0f}%）")
    # 冻结日期展示：冻结时同时显示真实今天作对照，方便确认复现基准
    real = real_today_date()
    if today_is_frozen():
        lines.append(f"- 冻结日期：{today_date():%Y-%m-%d}（真实今天 {real:%Y-%m-%d}）")
    else:
        lines.append(f"- 未冻结（真实今天 {real:%Y-%m-%d}）")
    lines.append(f"- 检测器自检 {st_mark} {st_pass}/{st_total}")
    if not st_ok:
        failed_st = [s for s in selftest if not s["passed"]]
        detail = "；".join(f"{s['name']}（{s['detail']}）" for s in failed_st)
        lines.append(f"- ⚠️ 检测器自检失败：{detail}")
    lines.append("")

    # 多轮稳定性复跑汇总（只做加法，不改单轮判分口径）
    if len(rounds_rows) > 1:
        round_parts = [f"第{i + 1}轮 {_passed(r)}/{n}" for i, r in enumerate(rounds_rows)]
        min_pass = min(_passed(r) for r in rounds_rows)
        lines.append("## 稳定性复跑")
        lines.append("｜".join(round_parts) + f"｜{len(rounds_rows)}轮最低 {min_pass}/{n}")
        # 轮间翻转：同一用例在不同轮 pass 不一致；按 id 建字典对齐，避免依赖行序
        pass_by_round = [{r["id"]: r["pass"] for r in rr} for rr in rounds_rows]
        all_ids: list[str] = []
        for pr in pass_by_round:
            all_ids.extend(i for i in pr if i not in all_ids)
        flip = [cid for cid in all_ids
                if len({pr.get(cid) for pr in pass_by_round}) > 1]
        lines.append("轮间翻转（不稳定用例）：" + ("、".join(flip) if flip else "无"))
        lines.append("")
        lines.append(f"### 明细表（第 {worst_idx + 1} 轮，通过率最低）")
        lines.append("")

    lines.append(
        "| ID | 场景召回 | 实体召回 | 记忆复用 | DAG | 日期自洽 | 日期冲突 | 升序 | 跳过 | "
        "假依赖 | 禁词 | 工具 | 耗时(s) | 失败 | 泄露 | 引用 | 字段 | 矛盾 | 结果 |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        # 记忆复用：单轮用例不适用显示 —；多轮用例显示是否命中
        is_multi = bool((cases_by_id.get(r["id"]) or {}).get("turns"))
        mr_cell = _mark(r["memory_reuse"]) if is_multi else "—"
        lines.append(
            f"| {r['id']} "
            f"| {int(r['scene_recall']*100)}% "
            f"| {int(r['entity_recall']*100)}% "
            f"| {mr_cell} "
            f"| {_mark(r['dag_ok'])} "
            f"| {_mark(r['date_ok'])} "
            f"| {_mark(not r['date_conflict'])} "
            f"| {_mark(r['timeline_ok'])} "
            f"| {r['timeline_skipped'] or '—'} "
            f"| {_fake_dep_cell(r)} "
            f"| {_mark(r['not_cover_ok'])} "
            f"| {_tool_mark(r['tool_status'])} "
            f"| {r['seconds']} "
            f"| {_mark(r['failed'])} "
            f"| {_mark(r['leak'])} "
            f"| {_mark(r.get('ref_ok', True))} "
            f"| {int((r.get('field_completeness', 1.0)) * 100)}% "
            f"| {_mark(not r.get('contradiction', False))} "
            f"| {_mark(r['pass'])} |"
        )
    lines.append("")
    lines.append("## 汇总")
    lines.append(
        f"通过 {passed}/{n}｜场景召回 {scene_avg:.0f}%｜实体召回 {entity_avg:.0f}%｜"
        f"记忆复用 {mr_pass}/{len(multi_rows)}（多轮）｜"
        f"DAG 正确 {dag_pct:.0f}%｜日期自洽 {date_pct:.0f}%｜"
        f"工具调用成功率 {tool_rate:.0f}%（{tool_ok}/{len(called)}）｜"
        f"假依赖已降级 {fake_degraded_total} 条｜未降级 {fake_remaining_total} 条｜"
        f"环境波动 {env_total} 条｜"
        f"离线兜底 {offline_cnt} 条｜"
        f"时间跳过 {skip_total} 条｜"
        f"引用合法 {ref_pct:.0f}%｜字段完整 {fc_avg:.0f}%｜疑似矛盾 {contra_cnt} 条（warning，不计通过）｜"
        f"p50 {percentile(times,50):.2f}s / p95 {percentile(times,95):.2f}s / "
        f"max {max(times) if times else 0:.2f}s｜失败 {failed_cnt} 条｜泄露 {leak_cnt} 条"
    )
    # token 用量：由 executor 的 usage_total 汇总（calls = 场景模型成功调用次数）
    calls = sum(int((r.get("usage_total") or {}).get("calls") or 0) for r in rows)
    pt = sum(int((r.get("usage_total") or {}).get("prompt_tokens") or 0) for r in rows)
    ct = sum(int((r.get("usage_total") or {}).get("completion_tokens") or 0) for r in rows)
    if calls:
        avg_total, avg_in, avg_out = (pt + ct) / calls, pt / calls, ct / calls
    else:
        avg_total = avg_in = avg_out = 0.0
    price = settings.llm_price_per_1k
    money = f"¥{(pt + ct) / 1000 * price:.4f}" if price > 0 else "未配置单价（LLM_PRICE_PER_1K=0）"
    lines.append(
        f"单次平均 tokens {avg_total:.0f}（输入 {avg_in:.0f} / 输出 {avg_out:.0f}），"
        f"按官方价估算 {money}"
    )
    lines.append("说明：耗时仅累计 agent.invoke，不含记忆抽取（生产已异步）。")
    lines.append("")

    # 指标分母表：分母全部由 cases.jsonl 现算，避免手写
    date_expr = re.compile(r"\d{1,2}\s*[-月]\s*\d{1,2}|今天|明天|后天|周[一二三四五六日]|月底|周末")
    all_cases = list(cases_by_id.values())
    total_cases = len(all_cases)

    def _den(pred) -> int:
        return sum(1 for c in all_cases if pred(c))

    scene_eligible = _den(lambda c: bool(c.get("scenes")))
    entity_eligible = _den(lambda c: bool(c.get("must_cover")))
    date_eligible = _den(lambda c: bool(date_expr.search(
        (c.get("query") or "") + " " + " ".join(c.get("turns") or []))))
    dep_eligible = _den(lambda c: c.get("expect_dag") == "dep" or len(c.get("scenes") or []) >= 2)
    pack_eligible = _den(lambda c: "pack" in (c.get("scenes") or []))
    nc_eligible = _den(lambda c: bool(c.get("must_not_cover")))
    conflict_cnt = sum(1 for r in rows if r.get("date_conflict"))
    asc_ok = sum(1 for r in rows if r.get("timeline_ok"))
    nc_ok = sum(1 for r in rows if r.get("not_cover_ok"))

    lines.append("## 指标分母表")
    lines.append("")
    lines.append("| 指标 | 结果 | 可证伪分母（cases.jsonl 现算） |")
    lines.append("|---|---|---|")
    lines.append(f"| 场景召回 | {scene_avg:.0f}% | {scene_eligible}/{total_cases} 条（scenes 非空） |")
    lines.append(f"| 实体召回 | {entity_avg:.0f}% | {entity_eligible}/{total_cases} 条（must_cover 非空） |")
    lines.append(f"| 记忆复用 | {mr_pass}/{len(multi_rows)} | {len(multi_rows)}/{total_cases} 条（turns 多轮） |")
    lines.append(f"| DAG 正确 | {dag_pct:.0f}% | {dep_eligible}/{total_cases} 条（dep 或多场景） |")
    lines.append(f"| 日期自洽 | {date_pct:.0f}% | {date_eligible}/{total_cases} 条（query/turns 含日期表达） |")
    lines.append(f"| 日期冲突 | {conflict_cnt} 条 | {date_eligible}/{total_cases} 条 |")
    lines.append(f"| 时间升序 | {asc_ok}/{n} | {n}/{total_cases} 条（评分行） |")
    lines.append(f"| 假依赖未降级 | {fake_remaining_total} 条 | {dep_eligible}/{total_cases} 条（dep 或多场景） |")
    lines.append(f"| 禁止词通过 | {nc_ok}/{n} | {nc_eligible}/{total_cases} 条（must_not_cover 非空） |")
    lines.append(f"| 工具调用成功 | {tool_rate:.0f}%（{tool_ok}/{len(called)}） | {pack_eligible}/{total_cases} 条（scenes 含 pack） |")
    lines.append(f"| 引用合法 | {ref_pct:.0f}% | {total_cases}/{total_cases} 条 |")
    lines.append(f"| 字段完整 | {fc_avg:.0f}% | {total_cases}/{total_cases} 条 |")
    lines.append(f"| 疑似矛盾 | {contra_cnt} 条 | {total_cases}/{total_cases} 条 |")
    lines.append("")

    failures = [r for r in rows if not r["pass"]]
    lines.append("## 失败用例清单")
    if not failures:
        lines.append("无。")
    else:
        for r in failures:
            note = (cases_by_id.get(r["id"]) or {}).get("note", "")
            lines.append(f"- **{r['id']}**：{r['reason']}（备注：{note}）")
    lines.append("")

    # 突变自检移到文末：判别力只在「## 突变自检」小节出现，首屏不出现
    lines.append("## 突变自检")
    lines.append("")
    mut = _mutation_numbers(n)
    if mut:
        lines.append(f"- {_mutation_summary()}")
        kinds = _mutation_kind_counts()
        if kinds:
            lines.append("- " + "｜".join(f"{k} {hit}/{tot}" for k, (hit, tot) in kinds.items()))
            if kinds["M3"][1] and kinds["M3"][0] == 0:
                lines.append("- M3 当前无对应检测器，不计入判别力")
    else:
        cn = _mutation_case_count()
        if cn is not None and cn != n:
            lines.append(f"- 突变报告已过期（{cn}≠本次条数 {n}），请重跑 mutate")
        else:
            lines.append("- 尚未生成（python scripts/eval/mutate.py --dir <dump 目录>）")
    lines.append("")
    lines.append(f"生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}")
    lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="只跑前 N 条")
    ap.add_argument("--id", action="append", default=None, help="只跑指定 id，可重复")
    ap.add_argument("--cases", default=str(CASES_PATH))
    ap.add_argument("--out", default=str(REPORT_PATH))
    ap.add_argument("--rounds", type=int, default=1, help="连续复跑 N 轮，输出稳定性汇总")
    ap.add_argument("--today", default=None, metavar="YYYY-MM-DD",
                    help="冻结今天为该日期（写入 JUXU_TODAY），让「这周三/下周一/月底」等相对时间解析可复现")
    ap.add_argument("--fake", action="store_true",
                    help="用确定性假模型跑（离线；未配置 LLM_API_KEY 时自动启用）")
    ap.add_argument("--dump", default=None, metavar="DIR",
                    help="把每条用例的完整 result 写成 DIR/{id}.json，供 mutate.py 做突变自检")
    ap.add_argument("--from-dump", default=None, metavar="DIR",
                    help="不调模型，直接用 DIR/{id}.json 重建报表（配合 mutate 刷新判别力）")
    args = ap.parse_args()

    # 冻结「今天」：必须在任何 today_date() 调用（agent.invoke / 报表）之前写入环境变量。
    # today_date() 每次调用都重读 JUXU_TODAY，不缓存，故此处设置后全链路立即生效。
    if args.today:
        os.environ["JUXU_TODAY"] = args.today

    if not args.from_dump and (args.fake or not settings.llm_api_key):
        _install_eval_fake_model()
        print("⚠️ 【假模型模式】未配置 LLM_API_KEY 或指定 --fake：结果仅验证记忆/多轮接线，"
              "不代表真实模型效果。", flush=True)

    cases = load_cases(Path(args.cases))
    if args.id:
        wanted = set(args.id)
        cases = [c for c in cases if c.get("id") in wanted]
    elif args.limit:
        cases = cases[: args.limit]

    if not cases:
        raise SystemExit("没有匹配的用例")

    def _add_usage(acc: dict, result) -> None:
        u = (result or {}).get("usage_total") or {}
        for k in ("prompt_tokens", "completion_tokens", "total_tokens", "calls"):
            acc[k] = acc.get(k, 0) + int(u.get(k) or 0)

    def run_one_round(round_no: int, total_rounds: int) -> list[dict]:
        if total_rounds > 1:
            print(f"\n===== 第 {round_no}/{total_rounds} 轮 =====", flush=True)
        rows = []
        dump_timings: dict[str, float] = {}   # 落盘每条用例的 agent.invoke 耗时，供 --from-dump 还原 p50
        round_timings: dict[str, float] = {}  # 本轮耗时侧车，随 _rounds/rN 一起落盘
        for i, case in enumerate(cases, 1):
            clear_all()  # 每条用例前清空记忆，保证多轮用例相互独立、互不污染
            turns = case.get("turns")
            display = turns[0] if turns else case.get("query", "")
            print(f"[{i}/{len(cases)}] {case['id']}: {display}", flush=True)
            result = None
            session = case.get("session")   # 多轮用例带会话 id：轮间继承上一轮计划，模拟真实对话
            usage_acc = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "calls": 0}
            # 只累计 agent.invoke 耗时；记忆抽取生产已异步，不计入用户侧耗时
            agent_elapsed = 0.0
            try:
                if turns:
                    # 多轮：顺序 invoke 每一轮，记忆在轮间累积；取最后一轮结果判分
                    for turn in turns:
                        t_invoke = time.perf_counter()
                        try:
                            result = _invoke_with_session(turn, session)
                        finally:
                            agent_elapsed += time.perf_counter() - t_invoke
                        _add_usage(usage_acc, result)
                        # 评测必须同步写记忆（图已不写），否则下一轮读不到上一轮的事实
                        _sync_write_memory(turn, result)
                        if session:
                            _save_session_turn(session, turn, result)
                else:
                    t_invoke = time.perf_counter()
                    try:
                        result = _invoke_with_session(case["query"], session)
                    finally:
                        agent_elapsed += time.perf_counter() - t_invoke
                    _add_usage(usage_acc, result)
                    # 同上：同步写记忆，保证同轮内的记忆复用也成立
                    _sync_write_memory(case["query"], result)
                    if session:
                        _save_session_turn(session, case["query"], result)
            except Exception as e:  # noqa: BLE001
                print(f"    !! invoke 异常: {type(e).__name__}: {e}", flush=True)
            elapsed = agent_elapsed
            if args.dump:
                # 突变自检的输入：保留 agent 原始返回值（含 plan / task_results / final_answer）
                dump_dir = Path(args.dump)
                dump_dir.mkdir(parents=True, exist_ok=True)
                payload = json.dumps(result, ensure_ascii=False, indent=2, default=str)
                # 根目录 = 最后一轮（mutate 用）；_rounds/rN = 每轮快照（--from-dump 重建稳定性用）
                round_dir = dump_dir / "_rounds" / f"r{round_no}"
                round_dir.mkdir(parents=True, exist_ok=True)
                (dump_dir / f"{case['id']}.json").write_text(payload, encoding="utf-8")
                (round_dir / f"{case['id']}.json").write_text(payload, encoding="utf-8")
                dump_timings[case["id"]] = round(elapsed, 3)
                round_timings[case["id"]] = round(elapsed, 3)
            row = score_case(case, result, elapsed)
            row["usage_total"] = usage_acc
            rows.append(row)
            flag = "✅" if row["pass"] else "❌"
            print(f"    {flag} {row['reason'] or '通过'} ({row['seconds']}s)", flush=True)
        if args.dump and dump_timings:
            # 耗时侧车：dump 只存 agent 原始返回，耗时单独落盘，--from-dump 时还原 p50
            (Path(args.dump) / "_timings.json").write_text(
                json.dumps(dump_timings, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (Path(args.dump) / "_rounds" / f"r{round_no}" / "_timings.json").write_text(
                json.dumps(round_timings, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        return rows

    cases_by_id = {c["id"]: c for c in cases}

    if args.from_dump:
        # 只重算报表：dump 已含 agent 原始返回，无需再调模型
        dump_dir = Path(args.from_dump)
        round_dirs = _round_dump_dirs(dump_dir)   # 新版 dump 带 _rounds/rN，可还原多轮稳定性
        if round_dirs:
            rounds_rows = []
            for rd in round_dirs:
                timings = _load_timings(rd)   # 还原该轮真实 agent.invoke 耗时，避免 p50 被压成 0
                rows = []
                for c in cases:
                    dumped = _load_dump(rd, c["id"])
                    row = score_case(c, dumped, timings.get(c["id"], 0.0))
                    row["usage_total"] = (dumped or {}).get("usage_total") or {}
                    rows.append(row)
                rounds_rows.append(rows)
            print(f"从 dump 重建报表：{len(cases)} 条 × {len(round_dirs)} 轮（{dump_dir}）", flush=True)
        else:
            timings = _load_timings(dump_dir)   # 还原真实 agent.invoke 耗时，避免 p50 被压成 0
            rows = []
            for c in cases:
                dumped = _load_dump(dump_dir, c["id"])
                row = score_case(c, dumped, timings.get(c["id"], 0.0))
                row["usage_total"] = (dumped or {}).get("usage_total") or {}
                rows.append(row)
            rounds_rows = [rows]
            print(f"从 dump 重建报表：{len(cases)} 条（{dump_dir}）", flush=True)
        for i, rows in enumerate(rounds_rows, 1):
            if len(rounds_rows) > 1:
                print(f"  --- 第 {i}/{len(rounds_rows)} 轮 ---", flush=True)
            for r in rows:
                flag = "✅" if r["pass"] else "❌"
                print(f"    {flag} {r['id']} {r['reason'] or '通过'}", flush=True)
    else:
        print(f"将运行 {len(cases)} 条用例 × {args.rounds} 轮…", flush=True)
        rounds_rows = [run_one_round(r + 1, args.rounds) for r in range(args.rounds)]

    # 检测器自检：不调模型、确定性，跑完所有轮后统一执行
    selftest = run_detector_selftest()
    st_pass = sum(1 for s in selftest if s["passed"])
    st_mark = "✅" if st_pass == len(selftest) else "❌"
    print(f"\n检测器自检 {st_mark} {st_pass}/{len(selftest)}", flush=True)

    report = build_report(rounds_rows, cases_by_id, selftest)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    print(f"\n报表已写入：{out}")
    # 顶部自检行 + 三轮结果 + 汇总行打到 stdout，方便直接看
    for ln in report.splitlines():
        if ln.startswith("- 检测器自检"):
            print(ln)
    if "## 稳定性复跑" in report:
        print(report.split("## 稳定性复跑")[1].strip().splitlines()[0])
    if "## 汇总" in report:
        print(report.split("## 汇总")[1].strip().splitlines()[0])


if __name__ == "__main__":
    main()
