# 居序Agent · 日常生活多事务统筹助手

一句话：用户说一段话，里面藏着几件生活琐事，Agent 自动拆开、并行处理、最后合成一份可执行方案。

TRAE AI 全国大学生创造力大赛 · 校园生活赛道参赛项目。

## 1. 它解决什么

日常生活里的麻烦很少是单点的：出门旅行常常同时涉及"清冰箱 + 打包 + 看民宿合同 + 调整日程"。
市面上工具都是一个功能一个入口，用户得自己拆、自己切、自己拼。本项目把这条路压成一句话。

## 2. 五个场景插件

| 场景 | 能力 | 知识库 |
|---|---|---|
| meal | 现有食材 → 菜谱 + 采购清单 + 易变质优先消耗 | kb_meal |
| pack | 目的地/天数/天气 → 分类打包清单 | kb_travel |
| repair | 故障现象 → 分步自查 + 能否自己修 + 风险 | kb_repair |
| doc | 合同/通知/退改规则 → 时间点、钱、坑点、签字前动作 | kb_contract |
| schedule | 撞期待办 → 冲突识别 + 时间表 | 无（推理型） |

## 3. 架构

```
用户输入
   ↓
router（LLM 结构化输出 RouteDecision）
   ↓  命中 1~5 个场景
Send 并行 fan-out
   ├─ meal_node    ├─ pack_node    ├─ repair_node
   ├─ doc_node     └─ schedule_node
   ↓  task_results 用 operator.add 归并
merge（纯代码模板渲染，不再让模型写一遍）
   ↓
最终答案
```

三个关键设计：
1. **intents 是列表** —— 允许一句话命中多个场景，这是"联动"的结构基础。
2. **Send 并行** —— 多插件同一轮执行，不是串行排队。
3. **merge 不走模型** —— 合并环节用固定模板，避免二次生成引入幻觉。
4. **merge 按 scene 聚合** —— 同一场景可能产出多个 task（例如 schedule 同时含本周占用与出差准备），合并时按 scene 去重合成一个小节，绝不重复渲染同一标题。

## 4. 目录

```
app/
├── config.py            配置（全部走 .env）
├── llm.py               LLM / 向量模型出口
├── prompt_loader.py     prompts/*.md 加载
├── graph/
│   ├── state.py         JuxuState
│   ├── router.py        意图路由节点
│   ├── builder.py       图装配 + Send 分发
│   └── nodes/           5 个场景节点 + merge
├── schemas/             Pydantic 结构化输出模型
├── rag/                 轻量 RAG（哈希向量 + JSON 索引，零重依赖）
├── api/chat.py          /api/chat
└── main.py              FastAPI 入口
data/knowledge/          四个场景知识库（md）
data/index/              建好的索引（可选提交）
frontend/index.html      单页对话界面
scripts/ingest.py        建索引脚本
tests/test_graph.py      离线冒烟测试
```

## 5. 跑起来（PyCharm）

1. 打开项目，解释器选 `.venv`（`Scripts\python.exe`）。
2. 如果 `.venv` 没建好：`python -m venv .venv`，然后
   `& ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt`（可加清华源加速）。
3. 复制 `.env.example` 为 `.env`，填 `LLM_API_KEY`。
4. 建索引：`python -m scripts.ingest`。
5. 启动：`uvicorn app.main:app --reload`，浏览器打开 http://127.0.0.1:8000 。
6. 跑测试：`python -m pytest -q`（离线，不需要 key）。

## 6. 如何加第六个插件

1. `app/schemas/scenes.py` 加输出模型；
2. `app/prompts/` 加同名 md；
3. `app/graph/nodes/` 加节点，内部调用 `run_scene_llm(...)`；
4. `builder.py` 的 `NODE_MAP` 加一行；
5. `router.md` 的场景表加一条；
6. `merge.py` 加一个渲染函数。

## 7. 答辩时值得强调的三点

- **不是问答机器人，是调度器**：判断"要做什么"比"说得对不对"更能体现 Agent 价值。
- **结构化输出压幻觉**：每个场景都有 Pydantic 模型，模型跑偏了也掉不进输出结构里。
- **知识库按场景隔离**：路由只能访问白名单库，跨域串答案在结构上就发生不了。

## 8. 已知边界

- 文档解析目前吃文本，PDF 需要先经 `pypdf` 抽文本再传入（原型阶段未做界面级上传）。
- 哈希向量适合几千条以内；量级变大后把 `rag/vectorstore.py` 的 `search()` 换成 Chroma/pgvector 即可，接口不用改。
- 未做多轮记忆，单次请求独立处理。
