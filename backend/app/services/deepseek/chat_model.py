"""DeepSeek 的 Responses 模型：在 `ChatOpenAI` 之上补齐官方扩展参数。

`ChatOpenAI` 只认识 OpenAI 的 `function` 工具；DeepSeek 另有由服务端执行的
联网工具（`deepseek_web_search` / `deepseek_read_url`），只能以自定义类型
出现在 `tools` 数组里，因此在载荷生成后追加，而不改动其它字段。
"""

from __future__ import annotations

import logging
from typing import Any

from langchain_openai import ChatOpenAI


logger = logging.getLogger(__name__)


class DeepSeekChatOpenAI(ChatOpenAI):
    """按 DeepSeek Responses API 规范构造请求的对话模型。

    Attributes:
        server_tools: 需要声明给服务端的工具类型名；为空时行为与 `ChatOpenAI` 一致。
    """

    server_tools: tuple[str, ...] = ()

    def _get_request_payload(
        self,
        input_: Any,
        *,
        stop: list[str] | None = None,
        **kwargs: Any,
    ) -> dict:
        """在标准载荷上追加服务端工具声明。

        Args:
            input_: LangChain 消息或消息列表。
            stop: 停止词；Responses API 不使用，仅透传。
            **kwargs: 其它调用参数。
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
