"""What the chat service needs from the outside world (ports).

- ``ChatModel``: an AI engine able to list its models and stream an answer.
  Implemented by ``app.adapters.ollama.OllamaClient``; replaced in the tests
  by ``FakeOllama`` (tests/conftest.py), which needs no GPU.
- ``ChatUnitOfWork`` / ``ConversationRepository``: the conversations and
  messages, in PostgreSQL (adapter: ``repository.py``).

``ChatChunk`` and ``ModelInfo`` are the engine-neutral objects exchanged
through the ``ChatModel`` port: the adapter translates the engine's own
protocol into them, so nothing else in the application knows that protocol.
They lived in ``ollama_client.py`` until v0.7.

See ``app/modules/users/ports.py`` for what a port is and why it exists.
"""

import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import datetime
from types import TracebackType
from typing import Protocol, Self

from app.modules.chat.models import Conversation, Message


# --- The AI engine ----------------------------------------------------------------
@dataclass(frozen=True)
class ChatChunk:
    """One piece of a streamed answer.

    Exactly one of ``thinking`` / ``content`` is usually set. The last chunk
    has ``done=True`` and carries the generation statistics.
    """

    thinking: str = ""
    content: str = ""
    done: bool = False
    token_count: int | None = None  # number of generated tokens
    total_ms: int | None = None  # total generation time in milliseconds


@dataclass(frozen=True)
class ModelInfo:
    """One model installed in the AI engine."""

    name: str  # full tag, e.g. "qwen3:4b" or "hf.co/user/repo:Q4_K_M"
    size_bytes: int  # size of the weights on disk (~ VRAM needed, before the KV cache)
    family: str | None
    parameter_size: str | None  # e.g. "4.0B"
    quantization: str | None  # e.g. "Q4_K_M"
    # What the model can do: "completion" (chat), "thinking" (reasoning),
    # "vision" (images), "tools", "embedding"...
    capabilities: tuple[str, ...]


class ChatModel(Protocol):
    """An AI engine. Every method raises ``errors.AIEngineError`` on failure."""

    async def version(self) -> str:
        """Version of the engine (health check)."""
        ...

    async def list_models(self) -> list[ModelInfo]:
        """Every model installed in the engine."""
        ...

    def stream_chat(
        self, model: str, messages: list[dict[str, str]], num_ctx: int
    ) -> AsyncIterator[ChatChunk]:
        """Send the conversation to ``model`` and yield the answer piece by piece."""
        ...


# --- The conversations ----------------------------------------------------------------
class ConversationRepository(Protocol):
    async def list_recent(self, user_id: uuid.UUID, limit: int = 50) -> list[Conversation]: ...

    async def get(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> Conversation | None: ...

    async def get_with_messages(
        self, conversation_id: uuid.UUID, user_id: uuid.UUID
    ) -> Conversation | None: ...

    async def recent_messages(self, conversation_id: uuid.UUID, limit: int) -> list[Message]: ...

    def add_conversation(
        self, conversation_id: uuid.UUID, user_id: uuid.UUID, title: str, model: str, *, created_at: datetime
    ) -> Conversation: ...

    def add_message(
        self,
        conversation_id: uuid.UUID,
        role: str,
        content: str,
        *,
        created_at: datetime,
        thinking: str | None = None,
        model: str | None = None,
        token_count: int | None = None,
        generation_ms: int | None = None,
    ) -> Message: ...

    async def touch(self, conversation_id: uuid.UUID, user_id: uuid.UUID, *, model: str) -> None: ...

    async def delete(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> bool: ...


class ChatUnitOfWork(Protocol):
    """One transaction over conversations and messages (see app.core.db.SqlUnitOfWork)."""

    conversations: ConversationRepository

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...


ChatUnitOfWorkFactory = Callable[[], ChatUnitOfWork]
