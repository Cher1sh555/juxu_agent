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
planner（LLM 结构化输出 TaskPlan：任务 + depends_on 依赖）
   ↓  存在 blocking missing 且不是补充轮？
ask（暂停，只追问一句）── 用户补充后进入下一轮
   ↓  否则
executor（Kahn 拓扑分层；同层任务并发执行；上游产物按字段下传）
   ↓  task_results / task_outputs / failed 归并
merge（纯代码模板渲染，按 scene 聚合，不让模型再写一遍）
   ↓
最终答案
```

> P5 之后 memory_writer 已从图中摘除：记忆抽取改由 API 层在响应后后台执行，首屏不再等这次模型调用。

三个关键设计：
1. **任务是一张 DAG** —— planner 用 depends_on 表达前提关系，一句话可拆成多个场景，这是"联动"的结构基础。
2. **同层并发** —— executor 按拓扑层调度，同一层的任务并发执行，不是串行排队。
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
│   ├── planner.py       规划节点（任务分解 + depends_on 依赖 + 缺信息）
│   ├── executor.py      执行器（Kahn 分层 + 同层并发 + 跨任务字段下传）
│   ├── field_whitelist.py 场景字段白名单 / 假依赖（同源依赖）剥离
│   ├── builder.py       图装配（planner → ask | executor → merge → END）
│   ├── router.py        历史实现，未接入图
│   └── nodes/           5 个场景节点 + ask / merge / memory_writer（已从图摘除）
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
   若 pytest 报 `PermissionError`（TEMP 不可写），先设置 `$env:TEMP` 到可写目录再跑，例如
   `$env:TEMP="$env:LOCALAPPDATA\Temp"`。

**常见问题**

- `pytest` 报 `PermissionError`：说明 TEMP 目录不可写；把 `$env:TEMP` 指到可写目录后重跑（见上一步）。
- 仓库根出现 `tmp*` 或 8 位随机目录/文件：TEMP 不可写时 tempfile 的回退产物；
  运行 `.\scripts\clean_tmp.ps1` 预览清单，确认后加 `-Execute` 删除。

## 6. 如何加第六个插件

1. `app/schemas/scenes.py` 加输出模型；
2. `app/prompts/` 加同名 md；
3. `app/graph/nodes/` 加节点，内部调用 `run_scene_llm(...)`；
4. `executor.py` 的 `NODE_MAP` 加一行；
5. `planner.md` 的场景与拆分规则加一条；
6. `merge.py` 加一个渲染函数。

## 7. 答辩时值得强调的三点

- **不是问答机器人，是调度器**：判断"要做什么"比"说得对不对"更能体现 Agent 价值。
- **结构化输出压幻觉**：每个场景都有 Pydantic 模型，模型跑偏了也掉不进输出结构里。
- **知识库按场景隔离**：各场景节点只能检索自己白名单内的库，跨域串答案在结构上就发生不了。

## 8. 已知边界

- 会话：同一 session 内支持改期/指代继承；不保留完整对话历史。
- 澄清：仅 pack（缺目的地/日期）与 doc（缺原文）会停下追问；其余场景以"假设 + 待确认"呈现。
- 规划：单次 LLM 规划 + 结构/字段双校验；校验失败降级为并行，不做自动重规划。
- 记忆：只存稳定属性与行程事实；答案内容不入库；余量类 7 天过期；无多用户鉴权。
- 知识库：4 个场景知识卡，仅作常识提示，不作为正确性依据。
- 部署：本地单用户，SQLite（WAL），无鉴权、无并发压测。
- 外部依赖：天气为 Open-Meteo 公共接口，无 SLA，已加缓存与失败降级。
- 评测：60 条确定性用例 + 突变自检 + 12 条人工盲评；非第三方基准。
