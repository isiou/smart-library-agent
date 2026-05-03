from langgraph.checkpoint.memory import MemorySaver

class CheckpointService:
    """Manages LangGraph checkpointer lifecycle.

    Uses MemorySaver (in-process) for conversation state management.
    thread_id = session_id provides per-session state isolation.

    Short-term state is cleared by default after each conversation turn
    via AgentService.clear_session_state(). Users can opt to keep state.
    """

    _saver: MemorySaver | None = None

    @classmethod
    def get_saver(cls) -> MemorySaver:
        if cls._saver is None:
            cls._saver = MemorySaver()
        return cls._saver

    @classmethod
    def reset(cls):
        cls._saver = None
