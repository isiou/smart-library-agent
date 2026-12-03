"""按 DeepSeek Responses API 规范构造的对话模型"""

from __future__ import annotations

import logging
from typing import Any

from langchain_openai import ChatOpenAI


logger = logging.getLogger(__name__)


class DeepSeekChatOpenAI(ChatOpenAI):
    """DeepSeek Responses 对话模型

    Attributes:
        server_tools: 需声明给服务端的工具类型名
    """

    server_tools: tuple[str, ...] = ()

    def _get_request_payload(
        self,
        input_: Any,
        *,
        stop: list[str] | None = None,
        **kwargs: Any,
    ) -> dict:
        """在标准载荷上追加服务端工具声明

        Args:
            input_: LangChain 消息或消息列表
            stop: 停止词，仅透传
            **kwargs: 其它调用参数
        """
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        if not self.server_tools:
            return payload

        tools = list(payload.get("tools") or [])
        declared = {item.get("type") for item in tools if isinstance(item, dict)}
        for name in self.server_tools:
            if name not in declared:
                tools.append({"type": name, "name": name})
        payload["tools"] = tools
        return payload
