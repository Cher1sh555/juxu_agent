"""突变自检：对 agent 真实返回值人为注入错误，验证判分器会「变红」。

用法：
  python scripts/eval/run_eval.py --fake --dump reports/mutation_dump
  python scripts/eval/mutate.py --dir reports/mutation_dump

三类变体（深拷贝后改，原文件不动）：
  M1 日期偏移：所有日期字符串 +1 天（完整 YYYY-MM-DD 与独立 MM-DD，含跨月/跨年，用 datetime 算）
             结构化证据 pack.resolved_departure / plan.inputs 是 ISO 日期，必须一并偏移，
             否则「日期被改错一天」这类缺陷只改了答案、没改证据，突变不成立。
  M2 实体删除：从 final_answer 删掉 must_cover 的第一项（答案里没有则跳过并计数）
  M3 重复渲染：task_results 复制一份（同 scene 同 data）

每个变体用同一 case 定义调 score_case，pass=True 即「判分器漏判」，逐条打印原因。
"""
import argparse
import copy
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.eval.rules import score_case

MUTATION_OUT = ROOT / "reports" / "mutation_report.md"

# 只偏移独立的 MM-DD：排除 2026-11-30 的年份前缀、14:00-16:00 的时间区间
_MD_RE = re.compile(r"(?<![\d\-])(\d{1,2})-(\d{1,2})(?![\d\-])")
# 完整 ISO 日期单独处理：结构化证据（resolved_departure / inputs.departure_date）用的是它，
# 若只偏移答案里的 MM-DD，突变改不到证据，日期断言永远不会红。
_ISO_RE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")


def load_cases(path: Path) -> list[dict]:
    cases = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            cases.append(json.loads(line))
    return cases


def _shift_text(text: str) -> str:
    def repl_iso(m: re.Match) -> str:
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3))) + timedelta(days=1)
        except ValueError:
            return m.group(0)
        return f"{d.year:04d}-{d.month:02d}-{d.day:02d}"

    text = _ISO_RE.sub(repl_iso, text)

    def repl(m: re.Match) -> str:
        try:
            d = date(2000, int(m.group(1)), int(m.group(2))) + timedelta(days=1)
        except ValueError:
            return m.group(0)          # 13-45 这类非法日期原样保留
        return f"{d.month:02d}-{d.day:02d}"

    return _MD_RE.sub(repl, text)


def _shift_dates(node):
    """递归偏移 result 里所有字符串中的日期（ISO 与独立 MM-DD）。"""
    if isinstance(node, str):
        return _shift_text(node)
    if isinstance(node, list):
        return [_shift_dates(x) for x in node]
    if isinstance(node, dict):
        return {k: _shift_dates(v) for k, v in node.items()}
    return node


def _drop_first_entity(result: dict, entry: str) -> bool:
    """删掉 must_cover 第一项（含其所有同义词）；答案里没有则返回 False。"""
    ans = result.get("final_answer") or ""
    hit = False
    for syn in [s for s in str(entry).split("|") if s]:
        if syn in ans:
            ans = ans.replace(syn, "")
            hit = True
    result["final_answer"] = ans
    return hit


def _canonical(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


def _why_missed(kind: str, row: dict, changed: bool) -> str:
    """变体没被判失败时，指出哪类指标漏判。"""
    if not changed:
        return {
            "M1": "结果中没有可偏移的日期（变体与原结果相同）",
            "M2": "答案里没有 must_cover 第一项（已跳过）",
            "M3": "无 task_results，复制后结果不变",
        }[kind]
    if kind == "M1":
        parts = []
        if row.get("date_ok") and not row.get("date_conflict"):
            parts.append("日期自洽/日期冲突未触发")
        if row.get("entity_recall", 0) >= 1.0:
            parts.append("实体召回未跌")
        return "、".join(parts) + "，判分器仍判通过"
    if kind == "M2":
        return f"实体召回仍为 {int(row.get('entity_recall', 0) * 100)}%，判分器未捕获"
    return "task_results 重复未被任何现有指标检测（建议补重复渲染指标）"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="run_eval --dump 生成的目录")
    ap.add_argument("--cases", default=str(Path(__file__).resolve().parent / "cases.jsonl"))
    ap.add_argument("--out", default=str(MUTATION_OUT))
    args = ap.parse_args()

    dump_dir = Path(args.dir)
    cases = {c["id"]: c for c in load_cases(Path(args.cases))}

    counts = {k: [0, 0] for k in ("M1", "M2", "M3")}  # [caught, 变体总数]，分母在循环后按 detail_rows 设
    detail_rows = []
    gaps = []
    missing_dump = []
    baseline_skipped = []

    for cid, case in cases.items():
        path = dump_dir / f"{cid}.json"
        if not path.exists():
            missing_dump.append(cid)
            continue
        original = json.loads(path.read_text(encoding="utf-8"))
        if original is None:  # invoke 抛异常的 dump，跳过（无内容可突变）
            missing_dump.append(cid)
            continue
        # 基线不通过的用例不能证明判别力：变体「变红」可能只是延续原有失败
        if not score_case(case, original, 0.0).get("pass"):
            baseline_skipped.append(cid)
            continue

        per_case = {}
        for kind in ("M1", "M2", "M3"):
            variant = copy.deepcopy(original)
            changed = True
            if kind == "M1":
                variant = _shift_dates(variant)
                changed = _canonical(variant) != _canonical(original)
            elif kind == "M2":
                covers = case.get("must_cover") or []
                changed = bool(covers) and _drop_first_entity(variant, covers[0])
            else:  # M3
                tr = variant.get("task_results") or []
                changed = bool(tr)
                variant["task_results"] = copy.deepcopy(tr) + copy.deepcopy(tr)

            row = score_case(case, variant, 0.0)
            caught = not row.get("pass")
            if caught:
                counts[kind][0] += 1
            per_case[kind] = caught
            if not caught:
                gaps.append((cid, kind, _why_missed(kind, row, changed)))

        detail_rows.append((cid, per_case))

    # 分母只算「实际参与测试」的用例（基线通过、有有效 dump 的 detail_rows），不再用 len(cases)
    for k in counts:
        counts[k][1] = len(detail_rows)

    # M3 结构性抓不到（无对应检测器）→ 从判别力分母剔除，宁可少一类也不让恒 0 拉低整体
    m3_active = counts["M3"][0] > 0
    active_kinds = [k for k in ("M1", "M2", "M3") if k != "M3" or m3_active]
    total_caught = sum(counts[k][0] for k in active_kinds)
    total = len(detail_rows) * len(active_kinds)
    pct = (total_caught / total * 100) if total else 0
    skipped = len(baseline_skipped) + len(missing_dump)
    summary = (f"判别力 {total_caught}/{total}"
               f"（可测 {len(detail_rows)}/{len(cases)}；跳过 {skipped}："
               f"基线未通过 {len(baseline_skipped)}、无 dump {len(missing_dump)}）")

    lines = ["# 突变自检报告", ""]
    lines.append(f"- 生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}")
    lines.append(f"- 用例数：{len(cases)}（dump 目录：{dump_dir}）")
    lines.append(f"- {summary}（{pct:.0f}%）")
    if not m3_active:
        lines.append("- M3 当前无对应检测器，不计入判别力")
    if baseline_skipped:
        lines.append(f"- 基线未通过、不计入判别力（{len(baseline_skipped)} 条）："
                     f"{', '.join(baseline_skipped)}")
    if missing_dump:
        lines.append(f"- 无有效 dump（已跳过）：{', '.join(missing_dump)}")
    lines.append("")
    lines.append("## 明细")
    lines.append("")
    lines.append("| ID | M1 日期偏移 | M2 实体删除 | M3 重复渲染 |")
    lines.append("|---|---|---|---|")
    for cid, per_case in detail_rows:
        cells = " ".join("✅" if per_case[k] else "❌" for k in ("M1", "M2", "M3"))
        m1, m2, m3 = cells.split()
        lines.append(f"| {cid} | {m1} | {m2} | {m3} |")
    lines.append("")
    lines.append("## 判分漏洞（变体未变红）")
    lines.append("")
    shown_gaps = [(c, k, w) for (c, k, w) in gaps if k != "M3" or m3_active]
    if shown_gaps:
        for cid, kind, why in shown_gaps:
            lines.append(f"- **{cid} {kind}**：{why}")
    else:
        lines.append("- 无：计入判别力的突变均被现有指标捕获。")
    lines.append("")

    report = "\n".join(lines)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")

    print(summary)
    print(f"报告已写入：{out}")
    if gaps:
        print(f"判分漏洞 {len(gaps)} 条（明细见报告）")


if __name__ == "__main__":
    main()
