import asyncio
import contextlib
from collections.abc import AsyncIterator

from app.services.agent_executor import AgentExecutor
from app.services.executors.react_executor import LangGraphReactExecutor


class AgentService:
    """Facade for agent execution.

    Delegates to an AgentExecutor implementation. Default is LangGraphReactExecutor
    (create_react_agent). Swap via set_executor_class() for custom graphs.
    """

    _executor: AgentExecutor | None = None
    _executor_class: type[AgentExecutor] = LangGraphReactExecutor
    _init_lock = asyncio.Lock()

    @classmethod
    def set_executor_class(cls, executor_class: type[AgentExecutor]) -> None:
        """Swap the executor implementation at runtime.

        Usage:
            AgentService.set_executor_class(CustomStateGraphExecutor)
        """
        if cls._executor is not None:
            with contextlib.suppress(RuntimeError):
                asyncio.ensure_future(cls._executor.shutdown())
        cls._executor_class = executor_class
        cls._executor = None

    @classmethod
    async def _get_executor(cls) -> AgentExecutor:
        if cls._executor is None:
            async with cls._init_lock:
                if cls._executor is None:
                    cls._executor = cls._executor_class()
                    await cls._executor.initialize()
        return cls._executor

    @classmethod
    async def run_stream(
        cls, messages: list[dict], user=None, session_id: str | None = None, keep_context: bool = False
    ) -> AsyncIterator[dict]:
        """Execute agent and stream events.

        Args:
            messages: Chat history as [{"role": "...", "content": "..."}]
            user: User ORM object (optional, for personalization)
            session_id: Session UUID (used as LangGraph thread_id)
            keep_context: If True, pass full history; if False, only current message
        """
        if not messages:
            yield {"type": "done", "data": {}}
            return

        executor = await cls._get_executor()
        content = messages[-1]["content"] if messages else ""
        history = messages[:-1] if keep_context else []

        async for event in executor.run_stream(user, session_id, content, history, keep_context):
            yield event

    @classmethod
    async def clear_session_state(cls, session_id: str) -> None:
        """Clear short-term conversation state for a session."""
        executor = await cls._get_executor()
        await executor.clear_state(session_id)
