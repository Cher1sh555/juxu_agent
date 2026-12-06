"""Planner 的输出结构：把一次输入拆成带依赖的任务 DAG。

与 router 的 intents（纯枚举、五个场景互不影响）不同，TaskPlan 用 depends_on 显式表达
「哪件事是另一件事的前提」，为后续 executor 按依赖调度提供结构基础。
本文件只定义结构与纯数据校验，不执行、不调度。
"""
from typing import Literal

from pydantic import BaseModel, Field

Scene = Literal["meal", "pack", "repair", "doc", "schedule"]


class Task(BaseModel):
    """一个待执行的场景任务；depends_on 引用同 plan 内其它 Task 的 id，构成 DAG。"""

    id: str = Field(description="任务编号，形如 t1、t2、t3，同一份 plan 内唯一")
    scene: Scene = Field(description="该任务归属的场景，只能是 5 个英文键之一")
    depends_on: list[str] = Field(
        default_factory=list,
        description="依赖的上游任务 id 列表；无依赖为空列表。只允许引用本 plan 内已存在的 id，禁止自依赖",
    )
    inputs: dict = Field(
        default_factory=dict,
        description='本任务的入参；若需要上游产物，注明来源，例如 {"eat_before_date": "取 t1 的出发日期"}',
    )
    reason: str = Field(description="为什么拆出这个任务、它要解决用户哪部分诉求")


class Missing(BaseModel):
    """缺信息项：blocking=True 时由 ask 节点先停下追问，用户补充后再继续执行。"""

    task_id: str = Field(description="缺信息所属的任务 id，必须存在于 tasks 里")
    field: str = Field(description="缺失的字段名，如 destination、departure_date")
    question: str = Field(description="向用户提的一个问题，必须一句话问完")
    blocking: bool = Field(default=False, description="为 True 时系统暂停执行、先追问")


class TaskPlan(BaseModel):
    tasks: list[Task] = Field(description="拆解后的任务列表，1~5 个；id 必须互不相同")
    user_goal: str = Field(description="用一句话复述用户的真实目标，供 executor 对齐方向")
    missing: list[Missing] = Field(default_factory=list, description="缺信息项，最多 1 条")


def validate_dag(plan: TaskPlan) -> list[str]:
    """纯数据层校验：返回违规描述列表；空列表表示是合法 DAG。

    校验项：
    - tasks 数量在 1~5 之间
    - id 非空且唯一
    - depends_on 中的每个 id 都必须在本 plan 的 tasks 里存在（无悬空引用）
    - 不允许自依赖
    - 不允许成环
    - missing 最多 1 条
    - missing.task_id 必须存在于 tasks 里
    """
    errors: list[str] = []
    tasks = plan.tasks

    # 数量校验：1~5 个
    if not (1 <= len(tasks) <= 5):
        errors.append(f"tasks 数量必须在 1~5 之间，当前为 {len(tasks)}")

    ids = [t.id for t in tasks]

    # 空 id / 重复 id
    seen: set[str] = set()
    for tid in ids:
        if not tid:
            errors.append("存在空任务 id")
        elif tid in seen:
            errors.append(f"任务 id 重复：{tid}")
        seen.add(tid)

    id_set = set(ids)
    for t in tasks:
        for dep in t.depends_on:
            if dep == t.id:
                errors.append(f"任务 {t.id} 自依赖")
            elif dep not in id_set:
                errors.append(f"任务 {t.id} 依赖了不存在的任务 id：{dep}")

    # missing 校验：最多 1 条；task_id 必须存在于本 plan 里
    if len(plan.missing) > 1:
        errors.append(f"missing 最多 1 条，当前为 {len(plan.missing)}")
    for m in plan.missing:
        if m.task_id not in id_set:
            errors.append(f"missing 指向了不存在的任务 id：{m.task_id}")

    # 环检测（Kahn 拓扑排序）——只在有效边上跑，避免上面已报错的边干扰
    indeg = {tid: 0 for tid in ids}
    adj: dict[str, list[str]] = {tid: [] for tid in ids}
    for t in tasks:
        for dep in t.depends_on:
            if dep in id_set and dep != t.id:
                adj[dep].append(t.id)
                indeg[t.id] += 1
    queue = [tid for tid, d in indeg.items() if d == 0]
    visited = 0
    while queue:
        cur = queue.pop()
        visited += 1
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)
    if visited != len(tasks):
        errors.append("任务依赖存在环，不是合法 DAG")

    return errors
