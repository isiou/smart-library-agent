from collections.abc import AsyncIterator

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.prebuilt import create_react_agent

from app.services.llm_service import LLMService
from app.services.rag_service import RAGService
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
                    "当用户询问图书位置时，先搜索图书，再查询位置。"
                    "当用户要求推荐图书时，先获取推荐结果，然后给出个性化介绍。"
                ),
            )
        return cls._agent

    @staticmethod
    def _should_use_rag(text: str) -> bool:
        """Quick keyword check — no LLM call needed."""
        keywords = [
            "如何", "怎么", "怎样", "什么", "为什么", "能不能", "可以", "需要",
            "须知", "流程", "条件", "开放时间", "借阅", "办理", "图书馆", "服务",
            "费用", "押金", "赔偿", "预约", "续借", "注册", "密码", "规则",
            "通知", "公告", "假期", "开馆", "闭馆", "时间", "自习", "WiFi",
            "研讨室", "视听室", "捐赠", "互借", "注销", "会员",
        ]
        return any(kw in text for kw in keywords)

    @classmethod
    async def run_stream(cls, messages: list[dict]) -> AsyncIterator[dict]:
        if not messages:
            yield {"type": "done", "data": {}}
            return

        # Extract last user message
        last_user_msg = ""
        for m in reversed(messages):
            if m["role"] == "user":
                last_user_msg = m["content"]
                break

        lc_messages = []
        for m in messages:
            if m["role"] == "user":
                lc_messages.append(HumanMessage(content=m["content"]))
            elif m["role"] == "assistant":
                lc_messages.append(AIMessage(content=m["content"]))
            elif m["role"] == "system":
                lc_messages.append(SystemMessage(content=m["content"]))

        yield {"type": "metadata", "data": {"status": "processing"}}

        # --- RAG: pre-retrieve before agent runs ---
        rag_context = ""
        rag_sources = []
        if cls._should_use_rag(last_user_msg):
            result = RAGService.retrieve(last_user_msg)
            rag_context = result.get("context", "")
            rag_sources = result.get("sources", [])
            if rag_sources:
                yield {"type": "sources", "data": {"items": rag_sources}}

        # Build system prompt with RAG context if available
        agent = cls._get_agent()
        if rag_context:
            system_msg = SystemMessage(content=(
                "你是一个智能图书馆管理员。请用中文回答，保持专业和友善。\n\n"
                f"以下是从知识库检索到的参考资料：\n\n{rag_context}\n\n"
                "请基于以上参考资料回答问题。如果参考资料不足以回答，请如实告知。"
            ))
            lc_messages = [system_msg, *lc_messages]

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
