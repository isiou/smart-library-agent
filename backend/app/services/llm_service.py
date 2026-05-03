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
