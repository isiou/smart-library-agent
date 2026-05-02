from collections.abc import Sequence
from typing import TypedDict

from langchain_core.messages import BaseMessage

class AgentState(TypedDict):
    messages: Sequence[BaseMessage]
    intent: str
    retrieved_docs: str
    tool_results: str
    next_action: str
