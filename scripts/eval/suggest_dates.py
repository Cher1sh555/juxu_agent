"""一次性建议工具：打印 pack 用例可人工核对的 must_dates 候选。

只读 cases.jsonl、只打印，不写任何文件；是否写进 cases.jsonl 由人工确认后手工完成。
多轮用例取最后一轮 query —— 判分只看最后一轮结果，日期断言也必须对最后一轮成立。

用法：
  python scripts/eval/suggest_dates.py
"""
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.graph.nodes.query_dates import resolve_query_anchors  # noqa: E402

CASES_PATH = Path(__file__).resolve().parent / "cases.jsonl"
BASE_TODAY = date(2026, 11, 26)  # 与评测基准日一致，suggest 才有可比性


def _last_query(case: dict) -> str:
    """多轮取最后一轮；单轮取 query。"""
    turns = case.get("turns") or []
    return turns[-1] if turns else (case.get("query") or "")


def main() -> None:
    packed = 0
    suggested = 0
    for line in CASES_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        case = json.loads(line)
        if "pack" not in (case.get("scenes") or []):
            continue
        packed += 1
        anchors = [a for a in resolve_query_anchors(_last_query(case), BASE_TODAY)
                   if a.kind == "date"]
        if not anchors:
            print(json.dumps({"id": case["id"], "suggest": [], "why": "no_anchor"},
                             ensure_ascii=False))
            continue
        suggested += 1
        dates: list[str] = []
        whys: list[str] = []
        for a in anchors:
            mmdd = f"{a.date.month:02d}-{a.date.day:02d}"
            if mmdd not in dates:
                dates.append(mmdd)
                whys.append(f"{a.expr}={mmdd}")
        print(json.dumps({"id": case["id"], "suggest": dates, "why": "；".join(whys)},
                         ensure_ascii=False))
    print(f"# pack 用例 {packed} 条，有锚点建议 {suggested} 条，其余 no_anchor")


if __name__ == "__main__":
    main()
