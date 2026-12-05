"""读者选项确认表单工具"""

from __future__ import annotations

from typing import Literal
from uuid import uuid4

from langchain_core.tools import tool
from pydantic import BaseModel, Field, field_validator, model_validator

from app.utils.context import get_cards_collector


class AskUserOption(BaseModel):
    """表单可选项"""

    value: str = Field(..., min_length=1, max_length=80, description="选项值，供程序使用")
    label: str = Field(..., min_length=1, max_length=60, description="展示给读者的选项文字")

    @field_validator("value", "label")
    @classmethod
    def strip_text(cls, value: str) -> str:
        """校验并清理选项文字

        Args:
            value: 待校验字段值

        Returns:
            文本结果

        Raises:
            ValueError: 异常情形
        """
        text = value.strip()
        if not text:
            raise ValueError("选项文字不能为空")
        return text


class AskUserQuestion(BaseModel):
    """表单问题"""

    id: str = Field(..., min_length=1, max_length=40, description="问题标识，题干内唯一")
    label: str = Field(..., min_length=1, max_length=120, description="问题文字")
    type: Literal["single", "multi"] = Field("single", description="单选或多选")
    required: bool = Field(True, description="是否必须选择")
    options: list[AskUserOption] = Field(..., min_length=2, max_length=6, description="2–6 个选项")

    @field_validator("id", "label")
    @classmethod
    def strip_text(cls, value: str) -> str:
        """校验并清理问题文字

        Args:
            value: 待校验字段值

        Returns:
            文本结果

        Raises:
            ValueError: 异常情形
        """
        text = value.strip()
        if not text:
            raise ValueError("问题文字不能为空")
        return text

    @model_validator(mode="after")
    def unique_options(self) -> AskUserQuestion:
        """校验同一问题的选项值不重复

        Returns:
            处理结果

        Raises:
            ValueError: 异常情形
        """
        values = [option.value for option in self.options]
        if len(values) != len(set(values)):
            raise ValueError("同一问题的选项值不能重复")
        return self


class AskUserInput(BaseModel):
    """确认表单工具的完整参数"""

    title: str = Field(..., min_length=1, max_length=60, description="表单标题")
    description: str = Field("", max_length=300, description="为什么需要读者选择")
    questions: list[AskUserQuestion] = Field(..., min_length=1, max_length=3, description="1–3 个问题")
    submit_label: str = Field("提交", min_length=1, max_length=20, description="提交按钮文字")
    submit_subject: str = Field(
        "",
        max_length=60,
        description="提交后自然语言消息的主题，如‘图书馆建模需求’；留空时使用表单标题",
    )
    submit_prefix: str = Field(
        "请根据我的选择继续。",
        max_length=120,
        description="读者提交后追加到用户消息末尾的指令",
    )

    @field_validator("title", "submit_label", "submit_prefix")
    @classmethod
    def strip_text(cls, value: str) -> str:
        """校验并清理表单文字

        Args:
            value: 待校验字段值

        Returns:
            文本结果

        Raises:
            ValueError: 异常情形
        """
        text = value.strip()
        if not text:
            raise ValueError("文字不能为空")
        return text

    @field_validator("submit_subject")
    @classmethod
    def strip_submit_subject(cls, value: str) -> str:
        """校验并清理提交主题

        Args:
            value: 待校验字段值

        Returns:
            文本结果
        """
        return value.strip()

    @model_validator(mode="after")
    def unique_questions(self) -> AskUserInput:
        """校验问题标识不重复

        Returns:
            处理结果

        Raises:
            ValueError: 异常情形
        """
        ids = [question.id for question in self.questions]
        if len(ids) != len(set(ids)):
            raise ValueError("问题 id 不能重复")
        return self


def _as_question(value) -> AskUserQuestion:
    """将字典或模型实例统一为问题模型"""
    return value if isinstance(value, AskUserQuestion) else AskUserQuestion.model_validate(value)


@tool(return_direct=True, args_schema=AskUserInput)
async def ask_user(
    title: str,
    description: str = "",
    questions: list[dict] | None = None,
    submit_label: str = "提交",
    submit_subject: str = "",
    submit_prefix: str = "请根据我的选择继续。",
) -> str:
    """
    工具作用：当需求存在真实歧义、必须由读者在有限选项中决定时，展示一张选择表单。
    使用条件：缺少读者的选择就无法给出正确结果时使用；能通过馆内工具查证的问题、寒暄、普通确认或开放写作不要使用。调用后本轮结束，不要替读者假设答案继续回答。
    参数与可选：`title` 为表单标题；`description` 为可选说明，解释为什么需要读者选择；`questions` 为 1–3 个问题，每题 `single` 或 `multi`，2–6 个选项；`submit_subject` 用于生成自然的“我的……需求”提交消息；`submit_label` 是按钮文字，`submit_prefix` 是提交后追加的指令。
    返回值：表单由界面展示，模型只会收到一行确认；不要复述选项或伪造读者的选择。
    失败与边界：只在对话请求内可用；参数超限时工具会拒绝，不得把任意 HTML、链接或脚本放进表单文字。
    Args:
        title: 标题
        description: 描述文本
        questions: 问题列表
        submit_label: 提交按钮文字
        submit_subject: 提交消息的主题
        submit_prefix: 提交后追加的指令
    """
    payload = AskUserInput.model_validate(
        {
            "title": title,
            "description": description,
            "questions": [_as_question(item).model_dump() for item in (questions or [])],
            "submit_label": submit_label,
            "submit_prefix": submit_prefix,
            "submit_subject": submit_subject,
        }
    )
    collector = get_cards_collector()
    if collector is None:
        return "当前无法展示确认表单，请直接用文字说明需要读者确认的内容。"

    card = {"id": f"form-{uuid4().hex[:12]}", **payload.model_dump()}
    if not collector.publish("form", "ask", [card]):
        return "本轮已展示过确认表单，请等待读者选择后再继续。"
    return "已向读者展示选项，等待选择。"
