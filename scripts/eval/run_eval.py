"""逐条真调 agent.invoke，按 rules.py 判分，输出 reports/eval_report.md。

用法：
  python scripts/eval/run_eval.py                  # 跑全部 30 条
  python scripts/eval/run_eval.py --limit 3        # 只跑前 3 条（调试）
  python scripts/eval/run_eval.py --id s10         # 单条复跑
  python scripts/eval/run_eval.py --id s10 --id s18
"""
import argparse
import json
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
from app.memory.db import clear_all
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
    return {"ok": "✅", "cached": "💾", "failed": "❌",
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
    skip_total = sum(r["timeline_skipped"] for r in rows)
    multi_rows = [r for r in rows if (cases_by_id.get(r["id"]) or {}).get("turns")]
    mr_pass = sum(1 for r in multi_rows if r.get("memory_reuse"))

    lines = []
    lines.append("# 评测报告")
    lines.append("")
    lines.append(f"- 生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}")
    lines.append(f"- 用例数：{n}")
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
        lines.append("")
        lines.append(f"### 明细表（第 {worst_idx + 1} 轮，通过率最低）")
        lines.append("")

    lines.append(
        "| ID | 场景召回 | 实体召回 | 记忆复用 | DAG | 日期自洽 | 日期冲突 | 升序 | 跳过 | "
        "假依赖 | 禁词 | 工具 | 耗时(s) | 失败 | 泄露 | 结果 |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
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
        f"时间跳过 {skip_total} 条｜"
        f"p50 {percentile(times,50):.2f}s / p95 {percentile(times,95):.2f}s / "
        f"max {max(times) if times else 0:.2f}s｜失败 {failed_cnt} 条｜泄露 {leak_cnt} 条"
    )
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
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="只跑前 N 条")
    ap.add_argument("--id", action="append", default=None, help="只跑指定 id，可重复")
    ap.add_argument("--cases", default=str(CASES_PATH))
    ap.add_argument("--out", default=str(REPORT_PATH))
    ap.add_argument("--rounds", type=int, default=1, help="连续复跑 N 轮，输出稳定性汇总")
    ap.add_argument("--fake", action="store_true",
                    help="用确定性假模型跑（离线；未配置 LLM_API_KEY 时自动启用）")
    args = ap.parse_args()

    if args.fake or not settings.llm_api_key:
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

    def run_one_round(round_no: int, total_rounds: int) -> list[dict]:
        if total_rounds > 1:
            print(f"\n===== 第 {round_no}/{total_rounds} 轮 =====", flush=True)
        rows = []
        for i, case in enumerate(cases, 1):
            clear_all()  # 每条用例前清空记忆，保证多轮用例相互独立、互不污染
            turns = case.get("turns")
            display = turns[0] if turns else case.get("query", "")
            print(f"[{i}/{len(cases)}] {case['id']}: {display}", flush=True)
            t0 = time.time()
            result = None
            try:
                if turns:
                    # 多轮：顺序 invoke 每一轮，记忆在轮间累积；取最后一轮结果判分
                    for turn in turns:
                        result = agent.invoke({"query": turn, "messages": []})
                else:
                    result = agent.invoke({"query": case["query"], "messages": []})
            except Exception as e:  # noqa: BLE001
                print(f"    !! invoke 异常: {type(e).__name__}: {e}", flush=True)
            elapsed = time.time() - t0
            row = score_case(case, result, elapsed)
            rows.append(row)
            flag = "✅" if row["pass"] else "❌"
            print(f"    {flag} {row['reason'] or '通过'} ({row['seconds']}s)", flush=True)
        return rows

    print(f"将运行 {len(cases)} 条用例 × {args.rounds} 轮…", flush=True)
    cases_by_id = {c["id"]: c for c in cases}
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
