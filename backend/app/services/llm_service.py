from collections.abc import AsyncIterator

from langchain_ollama import ChatOllama

from app.config import CHAT_MODEL, OLLAMA_BASE_URL

class LLMService:
    _instance = None

    def __init__(self):
        self.llm = ChatOllama(
            model=CHAT_MODEL,
            base_url=OLLAMA_BASE_URL,
            temperature=0.7,
        )

    @classmethod
    def get_instance(cls) -> "LLMService":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    async def stream_chat(self, messages: list[dict]) -> AsyncIterator[str]:
        from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

        role_map = {
            "user": HumanMessage,
            "human": HumanMessage,
            "assistant": AIMessage,
            "ai": AIMessage,
            "system": SystemMessage,
        }
        lc_messages = [role_map[m["role"]](content=m["content"]) for m in messages]

        async for chunk in self.llm.astream(lc_messages):
            content = chunk.content
            if isinstance(content, str) and content:
                yield content
