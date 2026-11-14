"""DeepSeek Responses API 的 LangChain 适配补丁。"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk


def install_reasoning_text_stream() -> None:
    """把 DeepSeek 的 `reasoning_text.delta` 接进 LangChain 的流式块。"""
    import langchain_openai.chat_models.base as base

    original = getattr(base, "_convert_responses_chunk_to_generation_chunk", None)
    if original is None or getattr(original, "_deepseek_reasoning_patched", False):
        return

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
                message = AIMessageChunk(
                    content=[
                        {
                            "type": "reasoning",
                            "summary": [
                                {
                                    "index": 0,
                                    "type": "summary_text",
                                    "text": delta,
                                }
                            ],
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
    base._convert_responses_chunk_to_generation_chunk = convert
