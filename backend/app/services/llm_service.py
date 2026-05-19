import threading

from langchain_ollama import ChatOllama

from app.config import CHAT_MODEL, LLM_TEMPERATURE, OLLAMA_BASE_URL


class LLMService:
    _instance = None
    _lock = threading.Lock()

    def __init__(self):
        self.llm = ChatOllama(
            model=CHAT_MODEL,
            base_url=OLLAMA_BASE_URL,
            temperature=LLM_TEMPERATURE,
        )

    @classmethod
    def get_instance(cls) -> "LLMService":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance
