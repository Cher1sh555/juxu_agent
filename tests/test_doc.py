"""文档节点离线测试：不调用真实 LLM，直接调 doc_node（无原文分支）。

覆盖 P1 早退阈值：query 含条款片段 → 给一般性解读，不许只回「请发原文」。
"""
from app.graph.nodes.doc import doc_node
from app.graph.nodes.merge import _render_doc


def _rendered(query: str) -> tuple[dict, str]:
    out = doc_node({"query": query, "slots": {}})
    data = out["task_results"][0]["data"]
    return data, _render_doc(data)


# ---------- P1：query 含「押金不退」→ needs_input 为 False，答案含「押金」 ----------
def test_clause_keyword_skips_early_exit_and_gives_reading():
    data, rendered = _rendered("合同里写押金不退，我能直接搬走吗")

    assert data["needs_input"] is False
    assert "押金" in rendered                       # 实体召回：答案必须提到押金
    assert "不建议直接搬走" in rendered             # 明确方向性结论
    assert "以合同原文为准" in rendered              # 末尾免责声明


def test_other_clause_keywords_also_skip_early_exit():
    for q in ("合同写违约金过高怎么办", "房东说要涨租金", "我想提前退租"):
        data, rendered = _rendered(q)
        assert data["needs_input"] is False, q
        assert "以合同原文为准" in rendered, q


# ---------- P1：query 完全无条款信息 → 仍早退索要原文 ----------
def test_no_clause_info_still_early_exits():
    data, rendered = _rendered("帮我看下这份合同")
    assert data["needs_input"] is True
    assert "请把合同" in rendered


def test_short_query_without_keyword_early_exits():
    data, _ = _rendered("看下这个")
    assert data["needs_input"] is True
