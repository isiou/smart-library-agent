"""Shared test fixtures.

Tests are offline by design: no network, no Ollama, no DeepSeek.
The `client` fixture starts the real app (so it does touch SQLite/ChromaDB on
disk), but nothing in this suite calls a remote service.
"""

import os


# Must be set before app.config is imported anywhere, so tests never require a
# DeepSeek key just to import the application.
os.environ.setdefault("LLM_PROVIDER", "ollama")
os.environ.setdefault("SEARCH_PROVIDER", "none")
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-production")

import httpx
import pytest


@pytest.fixture
def mock_httpx(monkeypatch):
    """Install a handler for outbound ``httpx.AsyncClient`` calls.

    The search providers construct their own ``AsyncClient``, so the class itself
    is patched to always use a ``MockTransport``.
    """

    def install(handler):
        real_client = httpx.AsyncClient

        def factory(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return real_client(*args, **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", factory)

    return install


@pytest.fixture
def client(monkeypatch):
    """A TestClient running the real app lifespan (SQLite + ChromaDB init).

    The reranker warm-up is stubbed so tests never trigger a multi-gigabyte
    HuggingFace download.
    """
    from app.services.reranker_service import RerankerService

    monkeypatch.setattr(RerankerService, "warm_up_async", classmethod(lambda cls: None))

    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
