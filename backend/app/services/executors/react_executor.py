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

        user_context = await self._build_user_context(user)

        lc_messages = [HumanMessage(content=user_context)]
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
            yield {"type": "error", "data": {"detail": str(e)}}
        else:
            yield {"type": "done", "data": {}}

    async def _build_user_context(self, user) -> str:
        """Build dynamic user-specific context appended as first HumanMessage."""
        if user is None:
            return ""

        parts: list[str] = []
        parts.append(f"- 姓名: {user.full_name}")
        parts.append(f"- 身份: {user.role}")
        if user.department:
            parts.append(f"- 院系: {user.department}")
        if user.major:
            parts.append(f"- 专业: {user.major}")

        prefs = user.preferences or {}
        interests = prefs.get("interests", [])
        if interests:
            parts.append(f"- 偏好兴趣: {', '.join(interests)}")

        memory_parts: list[str] = []
        if user.id:
            memory_text = await get_user_profile_text(user.id)
            if memory_text:
                memory_parts.append("[长期记忆]")
                memory_parts.append(memory_text)

            if self._store:
                ctx_item = await self._store.aget(
                    ("users", str(user.id), "context"), "persistent"
                )
                if ctx_item and ctx_item.value:
                    notes = ctx_item.value.get("notes", "")
                    interests_stored = ctx_item.value.get("interests", [])
                    if notes:
                        memory_parts.append(f"- 备注: {notes}")
                    if interests_stored:
                        memory_parts.append(f"- 兴趣: {', '.join(interests_stored)}")

        # parts.append(
        #     "请在交流和推荐图书时，主动结合该用户的专业、偏好和历史记录进行个性化回应。"
        # )

        parts.append(
            "请在推荐图书或有关用户身份的问答时，主动结合该用户的专业、偏好和历史记录进行个性化回应。"
        )

        profile_section = "\n".join(parts)
        memory_section = "\n".join(memory_parts) if memory_parts else ""

        return f"[当前用户身份画像]\n{profile_section}\n\n{memory_section}"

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
        await CheckpointService.reset()
        self._agent = None
