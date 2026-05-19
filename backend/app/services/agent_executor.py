from abc import ABC, abstractmethod
from collections.abc import AsyncIterator


class AgentExecutor(ABC):
    """Abstract interface for agent execution.

    Allows swapping between create_react_agent (default) and
    a custom StateGraph-based implementation in the future.

    Switch via: AgentService.set_executor_class(CustomStateGraphExecutor)
    """

    @abstractmethod
    async def initialize(self) -> None:
        """Initialize the agent (load models, create graph, etc.)."""
        ...

    @abstractmethod
    async def run_stream(
        self,
        user,
        session_id: str,
        content: str,
        history: list[dict],
        keep_context: bool = False,
    ) -> AsyncIterator[dict]:
        """Execute the agent and stream events.

        Yields dicts with keys: type, data
        Event types: metadata, token, tool_call, tool_result, error, done
        """
        ...

    @abstractmethod
    async def get_state(self, session_id: str) -> dict | None:
        """Get the current state for a session (thread)."""
        ...

    @abstractmethod
    async def clear_state(self, session_id: str) -> None:
        """Clear the state for a session (thread)."""
        ...

    @abstractmethod
    async def shutdown(self) -> None:
        """Clean up resources."""
        ...
