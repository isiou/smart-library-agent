from collections.abc import AsyncIterator

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.prebuilt import create_react_agent

from app.services.llm_service import LLMService
from app.tools.registry import ToolRegistry

class AgentService:
    _agent = None

    @classmethod
    def _get_agent(cls):
        if cls._agent is None:
            llm = LLMService.get_instance().llm
            tools = ToolRegistry.get_all()
            cls._agent = create_react_agent(
                model=llm,
                tools=tools,
                prompt=(
                    "你是一个智能图书馆管理员，帮助读者查找图书、了解规章制度、获取推荐。"
                    "请用中文回答，保持专业和友善。"
                    "当用户询问政策、流程、规则等问题时，使用 search_knowledge_base 检索知识库。"
                    "当用户询问图书位置时，先搜索图书，再查询位置。"
                    "当用户要求推荐图书时，调用 recommend_books 获取推荐。"
                    "如果用户同时提到多个类别（如 科幻和计算机），"
                    "将所有类别用逗号拼成一个字符串一次性传入，例如 recommend_books('科幻,计算机')。"
                ),
            )
        return cls._agent

    @classmethod
    async def run_stream(cls, messages: list[dict]) -> AsyncIterator[dict]:
        if not messages:
            yield {"type": "done", "data": {}}
            return

        lc_messages = []
        for m in messages:
            if m["role"] == "user":
                lc_messages.append(HumanMessage(content=m["content"]))
            elif m["role"] == "assistant":
                lc_messages.append(AIMessage(content=m["content"]))
            elif m["role"] == "system":
                lc_messages.append(SystemMessage(content=m["content"]))

        agent = cls._get_agent()

        yield {"type": "metadata", "data": {"status": "processing"}}

        full_response = ""
        try:
            async for event in agent.astream_events(
                {"messages": lc_messages},
                version="v2",
            ):
                kind = event.get("event", "")

                if kind == "on_tool_start":
                    tool_name = event.get("name", "")
                    tool_input = event.get("data", {}).get("input", {})
                    yield {
                        "type": "tool_call",
                        "data": {
                            "tool": tool_name,
                            "args": str(tool_input),
                            "status": "running",
                        },
                    }

                elif kind == "on_tool_end":
                    tool_name = event.get("name", "")
                    output = event.get("data", {}).get("output", "")
                    result_str = str(output.content) if hasattr(output, "content") else str(output)
                    yield {
                        "type": "tool_result",
                        "data": {
                            "tool": tool_name,
                            "content": result_str,
                        },
                    }

                elif kind == "on_chat_model_stream":
                    chunk = event.get("data", {}).get("chunk", None)
                    if chunk and hasattr(chunk, "content") and chunk.content:
                        token = chunk.content
                        if isinstance(token, str) and token:
                            full_response += token
                            yield {"type": "token", "data": {"text": token}}

        except Exception as e:
            yield {"type": "error", "data": {"detail": str(e)}}

        yield {"type": "done", "data": {}}
