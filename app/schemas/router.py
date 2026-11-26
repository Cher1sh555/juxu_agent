"""路由节点的输出结构：intents 允许多选，这是多任务联动的基础。"""
from typing import Literal

from pydantic import BaseModel, Field

Scene = Literal["meal", "pack", "repair", "doc", "schedule"]


class Slots(BaseModel):
    """从用户原话里抽取的公共入参，抽不到就留空，禁止编造。"""

    ingredients: list[str] = Field(default_factory=list, description="用户提到的现有食材")
    days: int | None = Field(default=None, description="涉及天数，例如出行几天")
    people: int | None = Field(default=None, description="用餐/同行人数")
    destination: str | None = Field(default=None, description="出行目的地城市")
    trip_type: Literal["旅游", "返校", "出差", "其他"] | None = None
    weather: str | None = Field(default=None, description="用户提到的天气情况")
    allergy: list[str] = Field(default_factory=list, description="忌口或过敏食材")
    symptom: str | None = Field(default=None, description="家电故障现象描述")
    doc_text: str | None = Field(default=None, description="用户粘贴的文档正文")
    todo_list: list[str] = Field(default_factory=list, description="待安排的事项")


class RouteDecision(BaseModel):
    intents: list[Scene] = Field(description="命中的场景，可多选，至少 1 个，最多 5 个")
    slots: Slots
