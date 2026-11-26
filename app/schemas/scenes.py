"""五个场景的结构化输出模型。"""
from pydantic import BaseModel, Field


# ---------- meal 饮食 ----------
class Recipe(BaseModel):
    name: str = Field(description="菜名")
    use_ingredients: list[str] = Field(default_factory=list, description="这道菜用到的现有食材")
    steps: list[str] = Field(default_factory=list, description="3~6 步，一句话一步，可执行")
    minutes: int = Field(default=15, description="预计用时（分钟）")


class MealPlan(BaseModel):
    recipes: list[Recipe]
    shopping_list: list[str] = Field(default_factory=list, description="需要额外采购的食材")
    expire_priority: list[str] = Field(default_factory=list, description="应优先消耗的易变质食材")
    note: str = Field(default="", description="忌口、分餐、储存的一句提示")


# ---------- pack 出行 ----------
class PackGroup(BaseModel):
    category: str = Field(description="类别，如：证件、衣物、洗漱、电子、药品")
    items: list[str]


class PackPlan(BaseModel):
    items: list[PackGroup]
    reminders: list[str] = Field(default_factory=list, description="容易忘的东西")
    weather_note: str = Field(default="", description="针对天气的穿衣/装备提示")
    departure_date: str = Field(default="", description="出发日期，供下游任务（如清空冰箱截止、行李准备提醒）消费")


# ---------- repair 居家自查 ----------
class RepairStep(BaseModel):
    step: str
    expect: str = Field(default="", description="这一步应该看到/听到什么")


class RepairPlan(BaseModel):
    symptom_summary: str
    steps: list[RepairStep]
    can_self_fix: bool = Field(description="是否属于用户可自行处理的安全问题")
    risk: str = Field(description="风险提示：燃气管路、漏电、漏水等必须停用报修的场景")
    service_hint: str = Field(default="", description="建议联系的维修类型/条件")


# ---------- doc 文档 ----------
class DocReview(BaseModel):
    summary: str = Field(description="三句话以内说清这份文件是什么、约束了谁")
    key_dates: list[str] = Field(default_factory=list, description="押金退还、起租、退订、缴费等时间点")
    money_terms: list[str] = Field(default_factory=list, description="押金、违约金、费用构成")
    risks: list[str] = Field(default_factory=list, description="对用户不利或容易踩坑的条款")
    action_suggestions: list[str] = Field(default_factory=list, description="签字/付款前要做的事")
    disclaimer: str = Field(default="以上仅为条款信息提炼，不构成法律意见")


# ---------- schedule 日程 ----------
class ScheduleItem(BaseModel):
    task: str
    slot: str = Field(description="时间槽，如：周三 14:00-16:00")


class SchedulePlan(BaseModel):
    conflicts: list[str] = Field(default_factory=list)
    plan: list[ScheduleItem]
    tips: list[str] = Field(default_factory=list)
