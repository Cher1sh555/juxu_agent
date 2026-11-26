"""离线冒烟测试：不调大模型，验证图装配、分发逻辑、合并渲染。"""
from langgraph.graph.state import CompiledStateGraph

from app.graph.builder import agent, build_graph
from app.graph.nodes.merge import merge_node
from app.graph.state import JuxuState


def test_graph_compiles():
    g = build_graph()
    assert isinstance(g, CompiledStateGraph)


test_graph_compiles


def test_merge_renders_all_scenes():
    state = {
        "task_results": [
            {"scene": "meal", "data": {"recipes": [{"name": "蛋炒饭", "use_ingredients": ["米饭", "鸡蛋"],
                                                    "steps": ["热锅下蛋", "下饭翻炒"], "minutes": 10}],
                                       "shopping_list": ["葱"], "expire_priority": ["牛奶"], "note": ""}},
            {"scene": "pack", "data": {"items": [{"category": "证件", "items": ["身份证"]}],
                                       "reminders": ["充电器"], "weather_note": "多雨"}},
        ]
    }
    out = merge_node(state)["final_answer"]
    assert "蛋炒饭" in out and "身份证" in out and "已同时处理 2 件事" in out


def test_agent_is_runnable_object():
    assert hasattr(agent, "ainvoke")


# ---------- doc 缺原文早退：不触发 LLM ----------
def test_doc_early_return_without_text(monkeypatch):
    from app.graph.nodes import _common, doc

    calls = {"n": 0}

    def spy(schema, temperature=0.0):
        calls["n"] += 1
        raise AssertionError("缺原文时不应调用 LLM")

    monkeypatch.setattr(_common, "get_structured_llm", spy)

    out = doc.doc_node({"query": "帮我看下酒店取消截止时间", "slots": {}})

    assert calls["n"] == 0                       # 全程没调模型
    data = out["task_results"][0]["data"]
    assert data.get("needs_input") is True
    assert "原文" in data.get("summary", "")


def test_doc_early_return_with_short_text(monkeypatch):
    from app.graph.nodes import _common, doc

    calls = {"n": 0}
    monkeypatch.setattr(_common, "get_structured_llm", lambda *a, **k: calls.__setitem__("n", calls["n"] + 1))

    out = doc.doc_node({"query": "看下合同", "slots": {"doc_text": "很短的几个字"}})
    assert calls["n"] == 0
    assert out["task_results"][0]["data"].get("needs_input") is True


# ---------- merge 渲染 needs_input：只输出 summary ----------
def test_merge_renders_needs_input_only_summary():
    state = {
        "task_results": [
            {"scene": "doc", "data": {"needs_input": True, "summary": "请把合同/通知原文发我"}}
        ]
    }
    out = merge_node(state)["final_answer"]
    assert "请把合同/通知原文发我" in out
    assert "关键时间点" not in out     # 不应渲染正常 doc 的字段标签


# ---------- merge 渲染 skipped：只给场景名 + 一句人话，不泄漏 reason ----------
def test_merge_renders_skipped_line():
    state = {
        "task_results": [
            {"scene": "meal", "task_id": "t2", "status": "skipped", "reason": "上游任务 t1 失败"},
        ]
    }
    out = merge_node(state)["final_answer"]
    assert "该模块本次未能生成" in out
    assert "上游任务 t1 失败" not in out          # reason 原文不许进答案


# ---------- merge 渲染 failed：reason 含异常字样时不得出现在 final_answer ----------
def test_merge_failed_hides_parser_exception():
    state = {
        "task_results": [
            {"scene": "schedule", "task_id": "t1", "status": "failed",
             "reason": "OutputParserException: Invalid JSON output received from LLM: ..."},
        ]
    }
    out = merge_node(state)["final_answer"]
    assert "OutputParserException" not in out
    assert "该模块本次未能生成" in out


# ---------- merge 渲染顺序：以 plan.tasks 为基准，不受 task_results 顺序影响 ----------
def test_merge_section_order_follows_plan():
    plan = {
        "tasks": [
            {"id": "t1", "scene": "pack"},
            {"id": "t2", "scene": "meal"},
            {"id": "t3", "scene": "schedule"},
        ]
    }
    # 故意打乱 task_results 的返回顺序（模拟线程完成先后不一）
    state = {
        "plan": plan,
        "task_results": [
            {"scene": "meal", "task_id": "t2", "data": {"recipes": [], "note": "m"}},
            {"scene": "schedule", "task_id": "t3", "data": {"plan": [], "tips": []}},
            {"scene": "pack", "task_id": "t1", "data": {"items": [], "reminders": []}},
        ],
    }
    out = merge_node(state)["final_answer"]
    # 小节顺序必须与 plan.tasks 一致：pack → meal → schedule
    assert out.index("【🧳 出行打包】") < out.index("【🍳 饮食与食材】") < out.index("【🗓️ 日程统筹】")


# ---------- merge needs_input 单独进【待补充】，不挂在场景标题下 ----------
def test_merge_needs_input_goes_to_pending_section():
    state = {
        "plan": {"tasks": [{"id": "t1", "scene": "pack"}, {"id": "t2", "scene": "doc"}]},
        "task_results": [
            {"scene": "pack", "task_id": "t1", "data": {"items": [], "reminders": []}},
            {"scene": "doc", "task_id": "t2", "data": {"needs_input": True, "summary": "请把原文发我"}},
        ],
    }
    out = merge_node(state)["final_answer"]
    assert "【待补充】" in out
    assert "请把原文发我" in out
    # needs_input 的 doc 不应再出现【📄 文档要点】正式小节
    assert "📄 文档要点" not in out


# ---------- merge 同 scene 聚合：两条结果只渲染一个小节 ----------
def test_merge_groups_same_scene_into_one_section():
    state = {
        "task_results": [
            {"scene": "doc", "data": {"summary": "合同A", "key_dates": ["d1"]}},
            {"scene": "doc", "data": {"summary": "合同B", "key_dates": ["d2"]}},
        ]
    }
    out = merge_node(state)["final_answer"]
    assert out.count("【📄 文档要点】") == 1     # 标题只出现一次（头部是不带括号的 label，不干扰）
    assert "d1" in out and "d2" in out           # 两条内容都在
    assert "已同时处理 1 件事" in out            # 按 scene 去重计数


# ---------- merge failed：只保留一层【场景名】，不再套【执行异常】标题 ----------
def test_merge_failed_no_double_bracket():
    state = {
        "task_results": [
            {"scene": "schedule", "task_id": "t1", "status": "failed", "reason": "boom"},
        ]
    }
    out = merge_node(state)["final_answer"]
    assert "执行异常" not in out                 # 外层标题已去掉
    assert out.count("🗓️ 日程统筹") == 1         # 场景名只出现一层
    assert "该模块本次未能生成" in out
