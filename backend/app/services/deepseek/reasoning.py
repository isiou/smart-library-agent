"""DeepSeek 思考正文到 LangChain 流式块的适配"""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.messages import AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk


logger = logging.getLogger(__name__)

_HOOK_NAME = "_convert_responses_chunk_to_generation_chunk"


def install_reasoning_text_stream() -> bool:
    """安装思考正文流式适配并报告是否生效

    Returns:
        布尔结果
    """
    import langchain_openai.chat_models.base as base

    original = getattr(base, _HOOK_NAME, None)
    if original is None:
        logger.warning(
            "langchain_openai.%s 不存在，DeepSeek 思考流式内容将无法显示；"
            "请核对 langchain-openai 版本并更新 app/services/deepseek/reasoning.py",
            _HOOK_NAME,
        )
        return False
    if getattr(original, "_deepseek_reasoning_patched", False):
        return True

    def convert(
        chunk: Any,
        current_index: int,
        current_output_index: int,
        current_sub_index: int,
        *args: Any,
        **kwargs: Any,
    ) -> tuple[int, int, int, ChatGenerationChunk | None]:
        """convert信息

        Args:
            chunk: 分块参数
            current_index: 整数结果
            current_output_index: 整数结果
            current_sub_index: 整数结果
            args: 参数参数
            kwargs: 参数参数

        Returns:
            处理结果
        """
        if getattr(chunk, "type", None) == "response.reasoning_text.delta":
            delta = getattr(chunk, "delta", "") or ""
            if delta:
                # 同一输出条目的 output_index 以首次出现为准
                item_id = getattr(getattr(chunk, "item", None), "id", None) or getattr(chunk, "item_id", None)
                item_output_indices = kwargs.get("item_output_indices")
                output_index = getattr(chunk, "output_index", current_output_index)
                if item_output_indices is not None and item_id is not None:
                    item_output_indices.setdefault(item_id, output_index)
                    output_index = item_output_indices[item_id]
                if output_index != current_output_index:
                    current_index += 1
                # 规范思考块中 content 与 summary 的形态
                message = AIMessageChunk(
                    content=[
                        {
                            "type": "reasoning",
                            "summary": [],
                            "content": [{"type": "reasoning_text", "text": delta}],
                            "index": current_index,
                        }
                    ],
                    response_metadata={"model_provider": "deepseek"},
                )
                return (
                    current_index,
                    output_index,
                    current_sub_index,
                    ChatGenerationChunk(message=message),
                )
        return original(
            chunk,
            current_index,
            current_output_index,
            current_sub_index,
            *args,
            **kwargs,
        )

    convert._deepseek_reasoning_patched = True  # type: ignore[attr-defined]
    setattr(base, _HOOK_NAME, convert)
    return True
