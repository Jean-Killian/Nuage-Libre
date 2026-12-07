"""Dependency injection of the chat module (see app/modules/users/deps.py).

``get_chat_model`` is THE place where the AI engine is chosen: Ollama
today. The tests replace it with ``FakeOllama``
(``app.dependency_overrides[get_chat_model]``, tests/conftest.py); a future
engine (llama.cpp, vLLM...) would only need a new adapter and this line.
"""

from fastapi import Depends

from app.adapters.ollama import OllamaClient
from app.core.config import Settings, get_settings
from app.modules.chat.catalog import ModelCatalog
from app.modules.chat.ports import ChatModel
from app.modules.chat.repository import SqlChatUnitOfWork
from app.modules.chat.service import ChatService, ConversationService


def get_chat_model(settings: Settings = Depends(get_settings)) -> ChatModel:
    # Cheap to build (it opens no connection: httpx opens one per call).
    return OllamaClient(settings.ollama_url, read_timeout=settings.ollama_read_timeout)


def get_model_catalog(
    engine: ChatModel = Depends(get_chat_model),
    settings: Settings = Depends(get_settings),
) -> ModelCatalog:
    return ModelCatalog(engine, default_model=settings.model)


def get_chat_service(
    engine: ChatModel = Depends(get_chat_model),
    settings: Settings = Depends(get_settings),
    catalog: ModelCatalog = Depends(get_model_catalog),
) -> ChatService:
    return ChatService(engine=engine, uow_factory=SqlChatUnitOfWork, settings=settings, catalog=catalog)


def get_conversation_service() -> ConversationService:
    return ConversationService(uow_factory=SqlChatUnitOfWork)
