"""记忆模块测试：存储 / 读取 / 写入 / 接线健壮性。

全部用临时 db 路径（monkeypatch db.DB_PATH 到 tmp_path），绝不污染真实 data/memory.db。
覆盖 8+ 条：幂等、读到、低置信度不生效、敏感过滤、一次性过滤、写失败不拖垮主链路、
clear 清空、忌口注入 meal 的 need.profile，以及 note 截断。
"""
import pytest

from app.memory import db, reader, writer
from app.schemas.memory import FactUpdate, MemoryWrite, ProfileUpdate


@pytest.fixture
def mem_db(tmp_path, monkeypatch):
    """每个测试一个干净的临时 sqlite 文件，并把 db 模块的 DB_PATH 指过去。"""
    path = tmp_path / "mem.db"
    monkeypatch.setattr(db, "DB_PATH", str(path))
    db.init_db()
    return path


class _FakeInvoker:
    def __init__(self, mw: MemoryWrite):
        self._mw = mw

    def invoke(self, messages):
        return self._mw


class _FakeMemLLM:
    """等价 get_structured_llm(schema, temperature)，返回固定 MemoryWrite 的 invoker。"""

    def __init__(self, mw: MemoryWrite):
        self._mw = mw

    def __call__(self, schema, temperature=0.0):
        return _FakeInvoker(self._mw)


# ---------- 1) init_db 幂等 ----------
def test_init_db_idempotent(mem_db):
    db.init_db()  # 再跑一次不应报错
    db.init_db()
    # 表存在：能正常写入
    db.upsert_profile("k", "v")
    assert {k: v for k, v, _ in db.load_profile()} == {"k": "v"}


# ---------- 2) 写 facts 后 load_context 能读到 ----------
def test_load_context_reads_facts(mem_db):
    db.upsert_fact("冰箱", "余量", "牛奶半盒", 0.9, True)
    ctx = reader.load_context("牛奶还能做什么")  # 与 "牛奶" 共享 2-gram
    values = [f["value"] for f in ctx["facts"]]
    assert "牛奶半盒" in values
    assert "牛奶半盒" in ctx["note"]


# ---------- 3) confidence 0.5 的 fact active=0，不进上下文 ----------
def test_low_confidence_fact_not_in_context(mem_db, monkeypatch):
    mw = MemoryWrite(
        fact_updates=[FactUpdate(subject="冰箱", attr="余量", value="牛奶半盒", confidence=0.5)],
        episode_summary="",
    )
    monkeypatch.setattr(writer, "get_structured_llm", _FakeMemLLM(mw))
    writer.extract_and_write("喝牛奶", "答案")

    ctx = reader.load_context("喝牛奶")
    assert not any(f["value"] == "牛奶半盒" for f in ctx["facts"])
    # 库里存了，但 active=0（待印证）
    with db._connect() as conn:
        row = conn.execute(
            "SELECT active FROM facts WHERE subject='冰箱' AND attr='余量'"
        ).fetchone()
    assert row is not None and row[0] == 0


# ---------- 4) 敏感信息不被写入 ----------
def test_sensitive_not_written(mem_db, monkeypatch):
    mw = MemoryWrite(
        profile_updates=[ProfileUpdate(key="手机号", value="13812345678")],
        fact_updates=[
            FactUpdate(subject="用户", attr="银行卡", value="6222021234567890123", confidence=0.9)
        ],
        episode_summary="",
    )
    monkeypatch.setattr(writer, "get_structured_llm", _FakeMemLLM(mw))
    writer.extract_and_write("我手机号是13812345678", "好的")

    assert "手机号" not in dict(db.load_profile())
    assert reader.load_context("x")["facts"] == []


# ---------- 5) 一次性信息不进 profile/facts ----------
def test_oneoff_not_written(mem_db, monkeypatch):
    mw = MemoryWrite(
        profile_updates=[ProfileUpdate(key="安排", value="明天下午三点开会")],
        fact_updates=[
            FactUpdate(subject="日程", attr="会议", value="明天下午三点开会", confidence=0.9)
        ],
        episode_summary="明天开会",
    )
    monkeypatch.setattr(writer, "get_structured_llm", _FakeMemLLM(mw))
    writer.extract_and_write("明天下午三点开会", "好的")

    assert dict(db.load_profile()) == {}
    assert reader.load_context("明天")["facts"] == []
    # episode 仍记录（episode 不受一次性过滤限制）
    assert db.count_episodes() == 1


# ---------- 6) writer 抛异常时：memory_writer_node 直接吞掉（节点已从图中摘除，直接测函数） ----------
def test_writer_node_swallows_extract_failure(tmp_path, monkeypatch):
    from app.graph.nodes import memory_writer

    # 隔离 db，避免污染真实 memory.db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "m.db"))

    # 记忆写入强制抛错 → 节点必须内部兜底：不抛异常、返回空 dict
    def _raise(*a, **k):
        raise RuntimeError("memory boom")

    monkeypatch.setattr(memory_writer, "extract_and_write", _raise)

    out = memory_writer.memory_writer_node(
        {"query": "去西安玩3天", "final_answer": "已同时处理 2 件事", "task_results": []}
    )
    assert out == {}


# ---------- 7) clear 之后 load_context 返回空 ----------
def test_clear_returns_empty(mem_db):
    db.upsert_profile("忌口", "香菜")
    db.upsert_fact("冰箱", "余量", "牛奶半盒", 0.9, True)
    assert reader.load_context("x")["profile"]  # 先确认写进去了
    db.clear_all()
    ctx = reader.load_context("x")
    assert ctx["profile"] == {}
    assert ctx["facts"] == []
    assert ctx["note"] == ""


# ---------- 8) 忌口入库后 meal 的 need["profile"] 含忌口（假模型端到端） ----------
def test_meal_need_profile_contains_avoid(mem_db, monkeypatch):
    from app.graph.nodes import meal
    from app.schemas.scenes import MealPlan

    db.upsert_profile("忌口", "香菜")
    db.upsert_profile("家所在城市", "北京")  # 非饮食键，不应进 meal 的 profile

    captured: dict = {}

    def fake_run_scene_llm(scene, schema, need, **kw):
        captured["need"] = need
        return MealPlan(recipes=[], shopping_list=[], expire_priority=[], note="")

    monkeypatch.setattr(meal, "run_scene_llm", fake_run_scene_llm)

    meal.meal_node(
        {"query": "今晚吃什么", "slots": {}, "task_outputs": {}, "depends_on": []}
    )

    profile = captured["need"]["profile"]
    assert profile.get("忌口") == "香菜"
    assert "家所在城市" not in profile  # meal 只取饮食相关


# ---------- 9) note 超过 8 条截断并标注总数 ----------
def test_note_truncates_over_eight(mem_db):
    for i in range(10):
        db.upsert_profile(f"键{i}", f"值{i}")
    ctx = reader.load_context("任意查询")
    assert "共 10 条，其余略" in ctx["note"]
    # 展示的项不超过 8（profile 10 条 + facts 0 → 10 项，截到 8）
    shown = ctx["note"].split("【用户长期画像】", 1)[1]
    shown = shown.split("（共", 1)[0]
    assert shown.count("；") + 1 <= 8


# ---------- 10) facts 写入后 meal 端到端 need["facts"] 非空（假模型） ----------
def test_meal_need_facts_populated(mem_db, monkeypatch):
    from app.graph.nodes import meal
    from app.schemas.scenes import MealPlan

    # 先写一条用户来源的余量 fact
    db.upsert_fact("冰箱", "余量", "牛奶半盒", 0.9, True, source="user")

    captured: dict = {}

    def fake_run(scene, schema, need, **kw):
        captured["need"] = need
        return MealPlan(recipes=[], shopping_list=[], expire_priority=[], note="")

    monkeypatch.setattr(meal, "run_scene_llm", fake_run)

    meal.meal_node(
        {"query": "今晚吃什么", "slots": {}, "task_outputs": {}, "depends_on": []}
    )

    facts = captured["need"].get("facts")
    assert facts, "need['facts'] 不应为空：facts 必须真正接到场景"
    assert any(f.get("value") == "牛奶半盒" for f in facts)
    # 结构必须是 [{subject,attr,value}]
    assert all({"subject", "attr", "value"} <= set(f) for f in facts)


# ---------- 11) m02 端到端：第一轮抽杭州 fact，第二轮复用杭州查天气（假模型 + 真 DB） ----------
def test_m02_destination_memory_reused_for_weather(mem_db, monkeypatch):
    from app.graph import planner
    from app.graph.builder import agent
    from app.graph.nodes import _common, pack
    from app.memory import writer
    from app.schemas.memory import FactUpdate, MemoryWrite
    from app.schemas.plan import Task, TaskPlan
    from app.schemas.scenes import PackPlan

    def _last_human(messages):
        return str(getattr(messages[-1], "content", "") or "") if messages else ""

    # 假 planner：两轮都只产出一个 pack 任务，且故意不填 destination。
    # 第二轮必须靠 plan_node 从记忆注入杭州，pack 才会查天气（证明记忆复用闭环）。
    def _plan(messages):
        return TaskPlan(
            user_goal="出行",
            tasks=[Task(id="t1", scene="pack", depends_on=[], inputs={}, reason="打包")],
        )

    def _pack(messages):
        return PackPlan(items=[])   # 杭州的出现靠 weather_info.city，由注入的 destination 决定

    # 假 writer：第一轮从「我下周一去杭州出差」抽出杭州 fact（模拟 memory.md 规则 2 生效）
    def _memory(messages):
        text = _last_human(messages)
        facts = []
        if "杭州" in text and "出差" in text:
            facts.append(FactUpdate(subject="出差", attr="目的地", value="杭州", confidence=0.8))
        return MemoryWrite(profile_updates=[], fact_updates=facts,
                           episode_summary="用户下周一去杭州出差" if facts else "")

    class _Fake:
        def __init__(self, schema, temperature=0.0):
            self.schema = schema

        def invoke(self, messages):
            if self.schema is TaskPlan:
                return _plan(messages)
            if self.schema is PackPlan:
                return _pack(messages)
            if self.schema is MemoryWrite:
                return _memory(messages)
            return self.schema.model_validate({})

    def _fake_get(schema, temperature=0.0):
        return _Fake(schema, temperature)

    class _FakeRetriever:
        def invoke(self, query):
            return []

    monkeypatch.setattr(planner, "get_structured_llm", _fake_get)
    monkeypatch.setattr(_common, "get_structured_llm", _fake_get)
    monkeypatch.setattr(_common, "get_retriever", lambda scene: _FakeRetriever())
    monkeypatch.setattr(writer, "get_structured_llm", _fake_get)

    # 假天气：city 回显传入的 destination → 只有注入了杭州才会查到杭州天气
    def _fake_weather(destination, departure, end):
        return {
            "city": destination,
            "range": [str(departure), str(end)],
            "days": [{"desc": "晴", "tmin": 12, "tmax": 20, "rain_prob": 10}],
        }

    monkeypatch.setattr(pack, "get_weather", _fake_weather)

    # 第一轮：写记忆
    r1 = agent.invoke({"query": "我下周一去杭州出差", "messages": []})
    assert r1.get("final_answer")
    # 记忆抽取已从图中摘除，测试需显式同步写（与 run_eval 一致），保证第二轮读得到
    writer.extract_and_write(
        "我下周一去杭州出差",
        r1.get("final_answer", ""),
        sorted({
            r.get("scene")
            for r in (r1.get("task_results") or [])
            if isinstance(r, dict) and r.get("scene")
        }),
    )

    # 断言：杭州被抽成 active fact（source=user）
    active = db.load_active_facts()
    assert any(row[2] == "杭州" for row in active), active

    # 第二轮：query 不含杭州，应从记忆复用杭州 → 答案含杭州且触发天气工具
    r2 = agent.invoke({"query": "还是下周一，帮我看下天气要注意什么", "messages": []})
    a2 = r2.get("final_answer", "")
    assert "杭州" in a2, a2
    assert "已查天气" in a2, a2
    # 更强断言：pack 的 weather_info.city 就是从记忆注入的杭州
    pack_data = next((r.get("data") for r in r2.get("task_results", []) if r.get("scene") == "pack"), {})
    wi = pack_data.get("weather_info") or {}
    assert wi.get("city") == "杭州", wi


# ---------- 12) 三轮否定：忌口香菜 → 现在能吃香菜了 → 第三轮不再注入香菜 ----------
def test_negation_deactivates_profile_three_turns(mem_db, monkeypatch):
    class _NegLLM:
        """按用户原句返回写入内容：首轮记忌口，次轮按 __CLEARED__ 作废。"""

        def __call__(self, schema, temperature=0.0):
            return self

        def invoke(self, messages):
            text = str(getattr(messages[-1], "content", "") or "")
            if "能吃香菜" in text:
                return MemoryWrite(
                    profile_updates=[ProfileUpdate(key="忌口", value="__CLEARED__")],
                    episode_summary="用户已能吃香菜",
                )
            if "忌口香菜" in text:
                return MemoryWrite(
                    profile_updates=[ProfileUpdate(key="忌口", value="香菜")],
                    episode_summary="用户忌口香菜",
                )
            return MemoryWrite(episode_summary="")

    monkeypatch.setattr(writer, "get_structured_llm", lambda schema, temperature=0.0: _NegLLM())

    # 第一轮：忌口入库，note 含香菜
    writer.extract_and_write("我忌口香菜", "好的，已记录")
    assert "香菜" in reader.load_context("晚饭吃什么")["note"]

    # 第二轮：用户否定旧偏好 → 写入 __CLEARED__，画像置为作废
    writer.extract_and_write("我现在能吃香菜了", "好的，已更新")

    # 第三轮：note 不再含香菜，画像里也没有忌口
    ctx3 = reader.load_context("今晚做个香菜拌牛肉")
    assert "香菜" not in ctx3["note"]
    assert "忌口" not in ctx3["profile"]
    # 库里保留作废标记，active=0（审计可查，但不再注入）
    with db._connect() as conn:
        row = conn.execute("SELECT value, active FROM profile WHERE key='忌口'").fetchone()
    assert row == ("__CLEARED__", 0)


# ---------- 16) 本轮显式更正覆盖旧画像（不被旧值污染） ----------
def test_load_context_override_city_from_query(mem_db):
    db.upsert_profile("常住城市", "西安")
    ctx = reader.load_context("我现在常住北京了")
    assert "西安" not in ctx["note"]
    assert "北京" in ctx["note"]
    assert "本轮更正" in ctx["note"]
    assert ctx["profile"].get("常住城市") == "北京"


# ---------- 17) clear_all 之后同一 session 不再继承上一轮计划 ----------
def test_clear_all_removes_session_plan(mem_db):
    db.save_turn("demo1", 1, "下周一去杭州出差三天",
                 {"tasks": [{"id": "t1", "scene": "pack"}]}, "已排好")
    assert db.load_last_plan("demo1") is not None
    db.clear_all()
    assert db.load_last_plan("demo1") is None
