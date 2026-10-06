"""Agent execution.

Builds and runs the LangGraph ReAct agent (`langchain.agents.create_agent`):
chat model + tools + SQLite checkpointer + SQLAlchemy-backed long-term store.

This module previously delegated to an `AgentExecutor` ABC with one real
implementation and one unimplemented placeholder. Both were removed: the
indirection had no callers and made the streaming path harder to follow.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage

from app.prompts import CHAT_SYSTEM_PROMPT, TOOL_GUIDANCE
from app.prompts.persona import DEFAULT_PERSONA, PERSONAS, build_persona_block, get_persona
from app.services.checkpoint_service import CheckpointService
from app.services.lifecycle_service import build_lifecycle_block, stage_for_user
from app.services.llm_factory import LLMService
from app.services.memory_store import LibraryMemoryStore, get_user_profile_text
from app.tools.registry import ToolRegistry


logger = logging.getLogger(__name__)

# Queries that should carry the reader profile. General questions (search, FAQ,
# regulations) skip it so the prompt stays small and tool-arg extraction stays clean.
_PERSONALIZATION_KEYWORDS = (
    "推荐",
    "想看",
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
    "按我的",
    "根据我的",
    "结合我的",
    "适合我的",
)


def _is_personalization_query(content: str) -> bool:
    """Check if a user query is related to recommendations or personal preferences."""
    return any(kw in content for kw in _PERSONALIZATION_KEYWORDS)


def _extract_text(chunk: Any) -> str:
    """Return only the *answer* text from a streamed chunk.

    DeepSeek reasoning lives in `additional_kwargs["reasoning_content"]` and must
    never reach the user-visible answer. Depending on `output_version`, `content`
    can also be a list of content blocks, so pick out text blocks explicitly and
    ignore anything typed as reasoning.
    """
    content = getattr(chunk, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") in (None, "text"):
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return ""


def _has_tool_calls(output: Any) -> bool:
    """Whether a completed model response is an intermediate tool-call turn."""
    if output is None:
        return False
    if isinstance(output, dict):
        calls = output.get("tool_calls") or output.get("invalid_tool_calls")
        if calls:
            return True
        # Some wrappers expose the message inside a generation envelope.
        for generation_group in output.get("generations") or []:
            for generation in generation_group:
                message = generation.get("message") if isinstance(generation, dict) else getattr(generation, "message", None)
                if _has_tool_calls(message):
                    return True
        return False
    return bool(getattr(output, "tool_calls", None) or getattr(output, "invalid_tool_calls", None))


class AgentService:
    """Process-wide agent runner. Lazily initialised, safe under concurrency."""

    _agent = None
    # One compiled graph per persona, sharing the model/tools/checkpointer/store.
    # Persona shapes *identity and tone*, so it belongs in the system prompt rather
    # than being re-explained to the model on every user turn. Building three small
    # graphs is far cheaper than rebuilding one per request.
    _agents: dict[str, object] = {}
    _store: LibraryMemoryStore | None = None
    # Safe to construct at import time: since Python 3.10 asyncio primitives bind to
    # the running loop on first use, not at construction.
    _init_lock = asyncio.Lock()

    @classmethod
    async def _get_agent(cls, persona_key: str | None = None):
        """Return (and lazily build) the agent compiled for ``persona_key``."""
        key = (persona_key or DEFAULT_PERSONA).strip().lower() or DEFAULT_PERSONA
        if key not in PERSONAS:
            key = DEFAULT_PERSONA

        cached = cls._agents.get(key)
        if cached is not None:
            return cached

        async with cls._init_lock:
            cached = cls._agents.get(key)
            if cached is not None:
                return cached

            if cls._store is None:
                cls._store = LibraryMemoryStore()

            agent = create_agent(
                model=LLMService.get_instance().llm,
                tools=ToolRegistry.get_all(),
                # Persona first so the base prompt's grounding/citation rules win on
                # conflict.
                system_prompt=build_persona_block(get_persona(key))
                + "\n"
                + CHAT_SYSTEM_PROMPT
                + TOOL_GUIDANCE,
                checkpointer=await CheckpointService.get_saver(),
                store=cls._store,
            )
            cls._agents[key] = agent
            if cls._agent is None:
                cls._agent = agent
            return agent

    @classmethod
    async def initialize(cls) -> None:
        """Build the default agent. Idempotent."""
        await cls._get_agent(None)

    @classmethod
    async def run_stream(
        cls,
        messages: list[dict],
        user=None,
        session_id: str | None = None,
        keep_context: bool = False,
        persona: str | None = None,
        use_reader_profile: bool = True,
    ) -> AsyncIterator[dict]:
        """Execute the agent and stream normalised events.

        Args:
            messages: Chat history as ``[{"role": ..., "content": ...}]``.
            user: User ORM object (optional, used for personalisation).
            session_id: Session UUID, used as the LangGraph ``thread_id``.
            keep_context: Pass the full history when True, else only the last turn.
            persona: Virtual-librarian persona key (Tier 1.4).
            use_reader_profile: Whether to include the signed-in reader profile for
                recommendation-style queries. This is separate from chat history.

        Yields dicts shaped ``{"type": ..., "data": {...}}`` with event types
        ``metadata``, ``token``, ``tool_call``, ``tool_result``, ``error``, ``done``.
        """
        if not messages:
            yield {"type": "done", "data": {}}
            return

        agent = await cls._get_agent(persona)

        lc_messages: list = []
        if keep_context:
            for m in messages[:-1]:
                if m["role"] == "user":
                    lc_messages.append(HumanMessage(content=m["content"]))
                elif m["role"] == "assistant":
                    lc_messages.append(AIMessage(content=m["content"]))

        content = messages[-1]["content"]

        # Context layers prepended to the current turn.
        #
        # The lifecycle block is injected on EVERY turn (unlike the reader profile,
        # which is only added for recommendation-style queries): the service focus for
        # a freshman genuinely differs from a graduating senior's, so it must apply to
        # ordinary questions too.
        context_parts: list[str] = []

        lifecycle_block = build_lifecycle_block(
            stage_for_user(user),
            department=getattr(user, "department", None),
            major=getattr(user, "major", None),
        )
        if lifecycle_block:
            context_parts.append(lifecycle_block)

        # Inject the reader profile only for recommendation-style queries.
        if use_reader_profile and _is_personalization_query(content):
            user_context = await cls._build_user_context(user)
            if user_context:
                context_parts.append(user_context)

        if context_parts:
            content = "\n\n".join(context_parts) + f"\n\n[用户当前问题]\n{content}"

        lc_messages.append(HumanMessage(content=content))

        yield {"type": "metadata", "data": {"status": "processing"}}

        full_response = ""
        # Buffer each model invocation until its end event tells us whether it
        # requested tools. Tool-call turns can contain transient prose that must
        # not be concatenated with the final answer.
        model_text_buffers: dict[str, list[str]] = {}
        try:
            async with asyncio.timeout(120):
                async for event in agent.astream_events(
                    {"messages": lc_messages},
                    config={"configurable": {"thread_id": session_id}},
                    version="v2",
                ):
                    kind = event.get("event", "")

                    if kind == "on_tool_start":
                        yield {
                            "type": "tool_call",
                            "data": {
                                "tool": event.get("name", ""),
                                "args": event.get("data", {}).get("input", {}),
                                "status": "running",
                            },
                        }

                    elif kind == "on_tool_end":
                        output = event.get("data", {}).get("output", "")
                        result_str = str(output.content) if hasattr(output, "content") else str(output)
                        yield {
                            "type": "tool_result",
                            "data": {"tool": event.get("name", ""), "content": result_str},
                        }

                    elif kind == "on_tool_error":
                        error_msg = str(event.get("data", {}).get("error", "Unknown tool error"))
                        yield {
                            "type": "tool_result",
                            "data": {
                                "tool": event.get("name", ""),
                                "content": f"Error: {error_msg}",
                            },
                        }

                    elif kind == "on_chat_model_start":
                        model_text_buffers[event.get("run_id", "")] = []

                    elif kind == "on_chat_model_stream":
                        token = _extract_text(event.get("data", {}).get("chunk"))
                        if token:
                            run_id = event.get("run_id", "")
                            model_text_buffers.setdefault(run_id, []).append(token)

                    elif kind == "on_chat_model_end":
                        run_id = event.get("run_id", "")
                        buffered_tokens = model_text_buffers.pop(run_id, [])
                        if not _has_tool_calls(event.get("data", {}).get("output")):
                            for token in buffered_tokens:
                                full_response += token
                                yield {"type": "token", "data": {"text": token}}

        except Exception as e:  # surface provider/network failures to the client
            logger.exception("Agent stream failed for session %s", session_id)
            yield {"type": "error", "data": {"detail": str(e) or repr(e)}}
        else:
            yield {"type": "done", "data": {}}

    @classmethod
    async def _build_user_context(cls, user) -> str:
        """Build a concise reader profile for personalisation queries only."""
        if user is None:
            return ""

        parts: list[str] = [f"当前读者: {user.full_name}（{user.role}）"]
        if user.department:
            parts.append(f"院系: {user.department}")
        if user.major:
            parts.append(f"专业: {user.major}")

        interests = (user.preferences or {}).get("interests", [])
        if interests:
            parts.append(f"兴趣: {', '.join(interests)}")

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

    @classmethod
    async def get_state(cls, session_id: str) -> dict | None:
        """Return the current LangGraph state for a session."""
        await cls.initialize()
        state = await cls._agent.aget_state({"configurable": {"thread_id": session_id}})
        return state.values if state else None

    @classmethod
    async def clear_session_state(cls, session_id: str) -> None:
        """Drop persisted conversation state for a session."""
        await cls.initialize()
        try:
            await CheckpointService.delete_thread(session_id)
        except Exception:
            logger.warning("Failed to clear checkpoint for thread %s", session_id)

    @classmethod
    async def shutdown(cls) -> None:
        """Release the agent and checkpointer (called on app shutdown)."""
        cls._agent = None
        cls._store = None
        await CheckpointService.reset()
