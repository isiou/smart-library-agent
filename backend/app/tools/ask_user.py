"""向读者展示有限选项的确认表单。"""

from __future__ import annotations

from typing import Literal
from uuid import uuid4

from langchain_core.tools import tool
from pydantic import BaseModel, Field, field_validator, model_validator

from app.utils.context import get_cards_collector


class AskUserOption(BaseModel):
    """表单中的一个可选项。"""

    value: str = Field(..., min_length=1, max_length=80, description="选项值，供程序使用")
    label: str = Field(..., min_length=1, max_length=60, description="展示给读者的选项文字")

    @field_validator("value", "label")
    @classmethod
    def strip_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("选项文字不能为空")
        return text


class AskUserQuestion(BaseModel):
    """表单中的一个问题。"""

    id: str = Field(..., min_length=1, max_length=40, description="问题标识，题干内唯一")
    label: str = Field(..., min_length=1, max_length=120, description="问题文字")
    type: Literal["single", "multi"] = Field("single", description="单选或多选")
    required: bool = Field(True, description="是否必须选择")
    options: list[AskUserOption] = Field(..., min_length=2, max_length=6, description="2–6 个选项")

    @field_validator("id", "label")
    @classmethod
    def strip_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("问题文字不能为空")
        return text

    @model_validator(mode="after")
    def unique_options(self) -> AskUserQuestion:
        values = [option.value for option in self.options]
        if len(values) != len(set(values)):
            raise ValueError("同一问题的选项值不能重复")
        return self


class AskUserInput(BaseModel):
    """ask_user 工具的完整参数。"""

    title: str = Field(..., min_length=1, max_length=60, description="表单标题")
    description: str = Field("", max_length=300, description="为什么需要读者选择")
    questions: list[AskUserQuestion] = Field(..., min_length=1, max_length=3, description="1–3 个问题")
    submit_label: str = Field("提交", min_length=1, max_length=20, description="提交按钮文字")
    submit_prefix: str = Field(
        "请根据我的选择继续。",
        max_length=120,
        description="读者提交后追加到用户消息末尾的指令",
    )

    @field_validator("title", "submit_label", "submit_prefix")
    @classmethod
    def strip_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("文字不能为空")
        return text

    @model_validator(mode="after")
    def unique_questions(self) -> AskUserInput:
        ids = [question.id for question in self.questions]
        if len(ids) != len(set(ids)):
            raise ValueError("问题 id 不能重复")
        return self


def _as_question(value) -> AskUserQuestion:
    return value if isinstance(value, AskUserQuestion) else AskUserQuestion.model_validate(value)


@tool(return_direct=True, args_schema=AskUserInput)
async def ask_user(
    title: str,
    description: str = "",
    questions: list[dict] | None = None,
    submit_label: str = "提交",
    submit_prefix: str = "请根据我的选择继续。",
) -> str:
    """
    工具作用：当需求存在真实歧义、必须由读者在有限选项中决定时，展示一张选择表单。
    使用条件：缺少读者的选择就无法给出正确结果时使用；能通过馆内工具查证的问题、寒暄、普通确认或开放写作不要使用。调用后本轮结束，不要替读者假设答案继续回答。
    参数与可选：`title` 为表单标题；`questions` 为 1–3 个问题，每题 `single` 或 `multi`，2–6 个选项；`submit_label` 是提交按钮文字，`submit_prefix` 会追加到读者提交后的消息末尾。
    返回值：表单由界面展示，模型只会收到一行确认；不要复述选项或伪造读者的选择。
    失败与边界：只在对话请求内可用；参数超限时工具会拒绝，不得把任意 HTML、链接或脚本放进表单文字。
    """
    payload = AskUserInput.model_validate(
        {
            "title": title,
            "description": description,
            "questions": [_as_question(item).model_dump() for item in (questions or [])],
            "submit_label": submit_label,
            "submit_prefix": submit_prefix,
        }
    )
    collector = get_cards_collector()
    if collector is None:
        return "当前无法展示确认表单，请直接用文字说明需要读者确认的内容。"

    card = {"id": f"form-{uuid4().hex[:12]}", **payload.model_dump()}
    if not collector.publish("form", "ask", [card]):
        return "本轮已展示过确认表单，请等待读者选择后再继续。"
    return "已向读者展示选项，等待选择。"


ask_user_tool = ask_user
