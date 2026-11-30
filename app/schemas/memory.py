"""记忆抽取的结构化输出 schema。"""
from typing import List

from pydantic import BaseModel, Field


class ProfileUpdate(BaseModel):
    key: str = Field(description="画像键名，如 忌口 / 常买 / 家所在城市 / 座位偏好")
    value: str = Field(description="画像值，简短可复用")


class FactUpdate(BaseModel):
    subject: str = Field(description="事实主体，如 用户 / 冰箱 / 行程")
    attr: str = Field(description="属性名")
    value: str = Field(description="属性值")
    confidence: float = Field(description="置信度 0~1；低于 0.6 存为待印证（active=0），不进上下文")


class MemoryWrite(BaseModel):
    profile_updates: List[ProfileUpdate] = Field(default_factory=list)
    fact_updates: List[FactUpdate] = Field(default_factory=list)
    episode_summary: str = Field(default="", description="本轮对话一句话摘要，可留空")
