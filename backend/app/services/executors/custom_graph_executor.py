from collections.abc import AsyncIterator
from typing import override

from app.services.agent_executor import AgentExecutor


class CustomStateGraphExecutor(AgentExecutor):
    """Placeholder for future custom LangGraph StateGraph implementation.

    Replace the default executor via:
        from app.services.agent_service import AgentService
        from app.services.executors.custom_graph_executor import CustomStateGraphExecutor
        AgentService.set_executor_class(CustomStateGraphExecutor)

    Expected custom graph features:
    - Custom state schema with memory fields
    - Multi-step reasoning with conditional edges
    - Tool selection based on user context
    - Explicit memory read/write nodes
    """

    @override
    async def initialize(self) -> None:
        raise NotImplementedError("Custom StateGraph executor not yet implemented")

    @override
    async def run_stream(
        self,
        user,
        session_id: str,
        content: str,
        history: list[dict],
        keep_context: bool = False,
    ) -> AsyncIterator[dict]:
        raise NotImplementedError("Custom StateGraph executor not yet implemented")

    @override
    async def get_state(self, session_id: str) -> dict | None:
        raise NotImplementedError("Custom StateGraph executor not yet implemented")

    @override
    async def clear_state(self, session_id: str) -> None:
        raise NotImplementedError("Custom StateGraph executor not yet implemented")

    @override
    async def shutdown(self) -> None:
        raise NotImplementedError("Custom StateGraph executor not yet implemented")
