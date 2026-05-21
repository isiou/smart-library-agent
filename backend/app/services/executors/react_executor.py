import asyncio
import logging
from collections.abc import AsyncIterator
from typing import override

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage

from app.prompts import CHAT_SYSTEM_PROMPT, TOOL_GUIDANCE
from app.services.agent_executor import AgentExecutor
from app.services.checkpoint_service import CheckpointService
from app.services.llm_service import LLMService
from app.services.memory_store import LibraryMemoryStore, get_user_profile_text
from app.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

# Keywords that indicate the user query may benefit from personalization context
_PERSONALIZATION_KEYWORDS = (
    "推荐",
    "喜欢",
    "想看",
    "兴趣",
    "偏好",
    "随便",
    "介绍几本",
    "有什么书",
    "帮我找",
    "适合我",
    "借什么",
    "推荐一下",
    "推荐几本",
    "最近看什么",
    "有什么推荐",
    "读什么",
    "找本书",
    "推荐本",
    "哪本好",
)


def _is_personalization_query(content: str) -> bool:
    """Check if a user query is related to recommendations or personal preferences."""
    return any(kw in content for kw in _PERSONALIZATION_KEYWORDS)


class LangGraphReactExecutor(AgentExecutor):
    """LangGraph create_agent backed by SqliteSaver + LibraryMemoryStore."""

    def __init__(self):
        self._agent = None
        self._store: LibraryMemoryStore | None = None
        self._init_lock = asyncio.Lock()

    @override
    async def initialize(self) -> None:
        llm = LLMService.get_instance().llm
        tools = ToolRegistry.get_all()
        checkpointer = await CheckpointService.get_saver()
        self._store = LibraryMemoryStore()
        self._agent = create_agent(
            model=llm,
            tools=tools,
            system_prompt=CHAT_SYSTEM_PROMPT + TOOL_GUIDANCE,
            checkpointer=checkpointer,
            store=self._store,
        )

    async def _ensure_initialized(self) -> None:
        if self._agent is not None:
            return
        async with self._init_lock:
            if self._agent is not None:
                return
            await self.initialize()

    @override
    async def run_stream(
        self,
        user,
        session_id: str,
        content: str,
        history: list[dict],
        keep_context: bool = False,
    ) -> AsyncIterator[dict]:
        await self._ensure_initialized()

        # Build message list — user context only injected for personalization queries
        lc_messages: list = []

        if keep_context and history:
            for m in history:
                if m["role"] == "user":
                    lc_messages.append(HumanMessage(content=m["content"]))
                elif m["role"] == "assistant":
                    lc_messages.append(AIMessage(content=m["content"]))

        # Selectively inject user profile only for recommendation/personalization queries
        final_content = content
        if _is_personalization_query(content):
            user_context = await self._build_user_context(user)
            if user_context:
                final_content = user_context + "\n\n[用户当前问题]\n" + content

        lc_messages.append(HumanMessage(content=final_content))

        config = {"configurable": {"thread_id": session_id}}

        yield {"type": "metadata", "data": {"status": "processing"}}

        full_response = ""
        try:
            async with asyncio.timeout(120):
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
                                "args": tool_input,
                                "status": "running",
                            },
                        }

                    elif kind == "on_tool_end":
                        tool_name = event.get("name", "")
                        output = event.get("data", {}).get("output", "")
                        result_str = (
                            str(output.content)
                            if hasattr(output, "content")
                            else str(output)
                        )
                        yield {
                            "type": "tool_result",
                            "data": {
                                "tool": tool_name,
                                "content": result_str,
                            },
                        }

                    elif kind == "on_tool_error":
                        tool_name = event.get("name", "")
                        error_msg = str(
                            event.get("data", {}).get("error", "Unknown tool error")
                        )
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
            error_msg = str(e) or repr(e)
            yield {"type": "error", "data": {"detail": error_msg}}
        else:
            yield {"type": "done", "data": {}}

    async def _build_user_context(self, user) -> str:
        """Build user-specific context for personalization queries only.

        Returns a concise profile with preferences and history for recommendation scenarios.
        Not called for general queries (search, FAQ, regulations).
        """
        if user is None:
            return ""

        parts: list[str] = []
        parts.append(f"当前读者: {user.full_name}（{user.role}）")
        if user.department:
            parts.append(f"院系: {user.department}")
        if user.major:
            parts.append(f"专业: {user.major}")

        prefs = user.preferences or {}
        interests = prefs.get("interests", [])
        if interests:
            parts.append(f"兴趣: {', '.join(interests)}")

        # Long-term memory (preference tags + borrowing history)
        if user.id:
            memory_text = await get_user_profile_text(user.id)
            if memory_text:
                parts.append("\n[阅读历史与偏好]")
                parts.append(memory_text)

        parts.append(
            "\n请根据以上读者画像，进行个性化图书推荐。"
            "推荐时说明推荐理由（与读者专业/偏好/借阅历史的关联），而非简单罗列。"
        )

        return "[读者画像 — 用于个性化推荐]\n" + "\n".join(parts)

    @override
    async def get_state(self, session_id: str) -> dict | None:
        await self._ensure_initialized()
        state = await self._agent.aget_state(
            {"configurable": {"thread_id": session_id}}
        )
        return state.values if state else None

    @override
    async def clear_state(self, session_id: str) -> None:
        """Clear conversation state for a session."""
        await self._ensure_initialized()
        try:
            checkpointer = await CheckpointService.get_saver()
            await checkpointer.adelete_thread(session_id)
            logger.debug("Cleared checkpoint for thread %s", session_id)
        except Exception:
            logger.warning("Failed to clear checkpoint for thread %s", session_id)

    @override
    async def shutdown(self) -> None:
        async with self._init_lock:
            await CheckpointService.reset()
            self._agent = None
