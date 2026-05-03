from collections.abc import AsyncIterator

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.prebuilt import create_react_agent

from app.services.agent_executor import AgentExecutor
from app.services.checkpoint_service import CheckpointService
from app.services.llm_service import LLMService
from app.services.memory_store import LibraryMemoryStore, get_user_profile_text
from app.tools.registry import ToolRegistry

SYSTEM_PROMPT_ID = "system-prompt"


class LangGraphReactExecutor(AgentExecutor):
    """LangGraph create_react_agent backed by MemorySaver + LibraryMemoryStore."""

    def __init__(self):
        self._agent = None
        self._store: LibraryMemoryStore | None = None

    async def initialize(self) -> None:
        llm = LLMService.get_instance().llm
        tools = ToolRegistry.get_all()
        checkpointer = CheckpointService.get_saver()
        self._store = LibraryMemoryStore()
        self._agent = create_react_agent(
            model=llm,
            tools=tools,
            checkpointer=checkpointer,
            store=self._store,
        )

    async def run_stream(
        self, user, session_id: str, content: str, history: list[dict], keep_context: bool = False
    ) -> AsyncIterator[dict]:
        if self._agent is None:
            await self.initialize()

        sys_prompt = await self._build_system_prompt(user)

        lc_messages = [SystemMessage(content=sys_prompt, id=SYSTEM_PROMPT_ID)]
        # When keep_context is True, include prior conversation history
        if keep_context and history:
            for m in history:
                if m["role"] == "user":
                    lc_messages.append(HumanMessage(content=m["content"]))
                elif m["role"] == "assistant":
                    lc_messages.append(AIMessage(content=m["content"]))
        lc_messages.append(HumanMessage(content=content))

        config = {"configurable": {"thread_id": session_id}}

        yield {"type": "metadata", "data": {"status": "processing"}}

        full_response = ""
        try:
            async for event in self._agent.astream_events(
                {"messages": lc_messages},
                config=config,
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

                elif kind == "on_tool_error":
                    tool_name = event.get("name", "")
                    error_msg = str(event.get("data", {}).get("error", "Unknown tool error"))
                    yield {
                        "type": "tool_result",
                        "data": {
                            "tool": tool_name,
                            "content": f"Error: {error_msg}",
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

    async def _build_system_prompt(self, user) -> str:
        base = (
            "你是一个智能图书馆管理员，帮助读者查找图书、了解规章制度、获取推荐。"
            "请用中文回答，保持专业和友善。"
        )

        if user is None:
            return base + self._tool_guidance()

        # Build user profile section from user record + long-term memory
        profile_parts = []
        profile_parts.append(f"- 姓名: {user.full_name}")
        profile_parts.append(f"- 身份: {user.role}")
        if user.department:
            profile_parts.append(f"- 院系: {user.department}")
        if user.major:
            profile_parts.append(f"- 专业: {user.major}")

        prefs = user.preferences or {}
        interests = prefs.get("interests", [])
        if interests:
            profile_parts.append(f"- 偏好兴趣: {', '.join(interests)}")

        # Load long-term memory section
        memory_parts = []
        if user.id:
            memory_text = await get_user_profile_text(user.id)
            if memory_text:
                memory_parts.append("[长期记忆]")
                memory_parts.append(memory_text)

            # Try store for additional context
            if self._store:
                ctx_item = await self._store.aget(("users", str(user.id), "context"), "persistent")
                if ctx_item and ctx_item.value:
                    notes = ctx_item.value.get("notes", "")
                    interests_stored = ctx_item.value.get("interests", [])
                    if notes:
                        memory_parts.append(f"- 备注: {notes}")
                    if interests_stored:
                        memory_parts.append(f"- 兴趣: {', '.join(interests_stored)}")

        profile_parts.append("请在交流和推荐图书时，主动结合该用户的专业、偏好和历史记录进行个性化回应。")

        profile_section = "\n".join(profile_parts)
        memory_section = "\n".join(memory_parts) if memory_parts else ""

        return f"{base}\n\n[当前用户身份画像]\n{profile_section}\n\n{memory_section}\n{self._tool_guidance()}"

    @staticmethod
    def _tool_guidance() -> str:
        return (
            "\n\n[工具使用指导]\n"
            "当用户询问一般的服务指南或常见问题时，使用 search_knowledge_base 检索知识库。\n"
            "当用户明确询问图书馆正式的规章制度或处罚条款时，使用 query_regulations 查询规章制度。\n"
            "当用户询问图书位置时，先搜索图书，再查询位置。\n"
            "当用户要求推荐图书时，调用 recommend_books 获取推荐。\n"
            "当用户在对话中明确表达对某类图书、某位作者、某个主题的偏好时，调用 remember_user_preference 记录。\n"
            "当用户对推荐结果做出反馈（感兴趣/不感兴趣）时，调用 log_recommendation_feedback 记录。"
        )

    async def get_state(self, session_id: str) -> dict | None:
        if self._agent is None:
            return None
        state = await self._agent.aget_state({"configurable": {"thread_id": session_id}})
        return state.values if state else None

    async def clear_state(self, session_id: str) -> None:
        """Clear short-term conversation state for a session.

        With MemorySaver, per-thread deletion is not supported.
        Instead, the agent starts fresh each turn because only the
        current message is passed (not history) — the checkpointer
        maintains state but each call starts a new conversation turn.

        To fully clear: switch to SqliteSaver or implement a custom
        checkpointer with per-thread deletion support.
        """
        # Deliberately a no-op with MemorySaver.
        # Each turn already starts fresh since run_stream only passes the
        # current user message, not the full history.

    async def shutdown(self) -> None:
        CheckpointService.reset()
        self._agent = None
