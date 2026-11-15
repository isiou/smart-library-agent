"""把 DeepSeek 的 `response.reasoning_text.delta` 接进 LangChain 的流式块。

LangChain 只映射 OpenAI 的 `response.reasoning_summary_text.delta`，而 DeepSeek
按 Responses API 规范返回 `response.reasoning_text.delta`：思考正文在 `content`
的 `reasoning_text` 子块里，`summary` 恒为空。不补这一步，深度思考会只有空块。
"""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.messages import AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk


logger = logging.getLogger(__name__)

_HOOK_NAME = "_convert_responses_chunk_to_generation_chunk"


def install_reasoning_text_stream() -> bool:
    """安装思考正文的流式适配，返回是否已生效。

    幂等：重复调用只补丁一次。上游改了私有函数名时返回 False 并告警——
    这种情况下深度思考会静默失效，必须留下日志而不是当作成功。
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
        if getattr(chunk, "type", None) == "response.reasoning_text.delta":
            delta = getattr(chunk, "delta", "") or ""
            if delta:
                # 同一输出条目的 output_index 以首次出现为准，避免思考块被拆成两段。
                item_id = getattr(getattr(chunk, "item", None), "id", None) or getattr(chunk, "item_id", None)
                item_output_indices = kwargs.get("item_output_indices")
                output_index = getattr(chunk, "output_index", current_output_index)
                if item_output_indices is not None and item_id is not None:
                    item_output_indices.setdefault(item_id, output_index)
                    output_index = item_output_indices[item_id]
                if output_index != current_output_index:
                    current_index += 1
                # 规范形状：思考正文在 content 的 reasoning_text，summary 为空。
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
