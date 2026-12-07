"""Chat business logic: the streamed exchange, and the saved conversations.

``ChatService`` orchestrates one chat exchange:

1. ``prepare()``  - runs *before* streaming starts, inside the HTTP request:
   checks the message, the conversation and the model, and loads the recent
   history. Errors here (message too long 413, unknown conversation 404,
   model not installed 422, AI engine down 503) can still be returned as a
   normal HTTP answer.
2. ``stream_reply()`` - an async generator consumed by FastAPI's
   ``StreamingResponse``: it relays the model's answer to the browser in
   real time and, once the answer is complete, saves everything.

Persistence strategy - one atomic transaction at the end
---------------------------------------------------------
The user message, the assistant answer (and, for a new chat, the
conversation itself) are written in a *single* transaction, only after the
model has finished answering:

- If generation fails (AI engine down, GPU out of memory...), nothing is
  written: the database never contains a question without an answer, and
  the user can simply retry.
- If the database write fails, the transaction is rolled back as a whole:
  there is never a half-saved exchange.

This is the "A" (Atomicity) of ACID. The trade-off: if the browser
disconnects in the middle of an answer, the exchange is not saved.

Event protocol sent to the browser (NDJSON, one JSON object per line):

    {"type": "conversation", "id": "...", "title": "...", "is_new": true, "model": "..."}
    {"type": "thinking", "text": "..."}   # model reasoning, 0..N times
    {"type": "content",  "text": "..."}   # answer text, 0..N times
    {"type": "error",    "text": "..."}   # something went wrong (ends the stream)
    {"type": "done", "message_id": "...", "model": "...", "token_count": 42, "generation_ms": 1234}

Model selection
---------------
The client may send the name of the model to use (drop-down menu). It is
checked against the installed models (``ModelCatalog``, allow-list). When no
model is sent, an existing conversation continues with the model of its
latest answer, and a new one uses the default model (``NUAGE_MODEL``).

Ownership
---------
Every exchange is made on behalf of a user (``user_id``, provided by
``app.modules.users.get_current_user_id``). A new conversation is created for that
user, and an existing one is only found if it belongs to them: someone
else's conversation id is answered exactly like an unknown one (404).

Dependencies (v0.7): ports only (``ports.py``). The AI engine is a
``ChatModel`` (Ollama in production, ``FakeOllama`` in the tests), the
database a factory of ``ChatUnitOfWork``. Unit-tested without database nor
GPU in tests/modules/chat/test_service.py.

``ConversationService`` lists, reads and deletes the saved conversations
(until v0.7 the router called the repository directly, skipping the
service layer).
"""

import json
import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime

from app.core.config import Settings
from app.core.db import PersistenceError
from app.modules.chat.catalog import ModelCatalog
from app.modules.chat.errors import AIEngineError, ConversationNotFoundError, MessageTooLongError
from app.modules.chat.models import Conversation
from app.modules.chat.ports import ChatModel, ChatUnitOfWorkFactory

logger = logging.getLogger(__name__)

TITLE_MAX_LENGTH = 60


@dataclass
class ChatContext:
    """Everything ``stream_reply`` needs, computed by ``prepare``."""

    conversation_id: uuid.UUID
    user_id: uuid.UUID  # owner of the conversation (the caller)
    is_new: bool
    title: str
    model: str
    user_message: str
    user_created_at: datetime
    # Full prompt sent to the model: history + the new user message.
    prompt: list[dict[str, str]]


def make_title(message: str) -> str:
    """Derive a conversation title from its first message (first line, truncated)."""
    first_line = message.strip().splitlines()[0] if message.strip() else "New conversation"
    if len(first_line) <= TITLE_MAX_LENGTH:
        return first_line
    return first_line[: TITLE_MAX_LENGTH - 1].rstrip() + "…"


def to_event(event_type: str, **fields: object) -> str:
    """Serialise one event as a single NDJSON line."""
    return json.dumps({"type": event_type, **fields}, default=str) + "\n"


class ChatService:
    def __init__(
        self,
        engine: ChatModel,
        uow_factory: ChatUnitOfWorkFactory,
        settings: Settings,
        catalog: ModelCatalog,
    ) -> None:
        self.engine = engine
        self.catalog = catalog
        # A *factory* rather than a session: the streaming generator outlives
        # the request handler, so it opens its own short unit of work at the
        # end instead of reusing one of the request.
        self.uow_factory = uow_factory
        self.settings = settings

    async def _resolve_model(self, requested: str | None, fallback: str) -> str:
        """Pick the model for this exchange.

        An explicitly requested model must be installed (raises
        UnknownModelError otherwise). The fallback (default model or the
        conversation's last model) is trusted: it comes from our own
        configuration or database, not from the client.
        """
        if requested is None:
            return fallback
        return await self.catalog.validate(requested)

    async def prepare(
        self,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID | None,
        message: str,
        model: str | None = None,
    ) -> ChatContext:
        """Validate the request against the database and build the model prompt.

        Read-only: nothing is written here (see module docstring).
        Raises MessageTooLongError, ConversationNotFoundError (unknown id,
        or not owned by ``user_id``), UnknownModelError, or AIEngineError
        (engine unreachable while checking the requested model).
        """
        # The schema already caps the message (first safety net); the
        # configurable limit (NUAGE_MAX_MESSAGE_LENGTH) is a business rule.
        if len(message) > self.settings.max_message_length:
            raise MessageTooLongError(self.settings.max_message_length)
        now = datetime.now(UTC)

        if conversation_id is None:
            # New conversation: the id is generated here, in Python, so it
            # can be sent to the browser immediately, before it exists in
            # the database.
            return ChatContext(
                conversation_id=uuid.uuid4(),
                user_id=user_id,
                is_new=True,
                title=make_title(message),
                model=await self._resolve_model(model, self.settings.model),
                user_message=message,
                user_created_at=now,
                prompt=[{"role": "user", "content": message}],
            )

        # A short read-only unit of work, closed BEFORE the AI engine is
        # asked anything: no database connection is held during an HTTP call.
        async with self.uow_factory() as uow:
            conversation = await uow.conversations.get(conversation_id, user_id)
            if conversation is None:
                raise ConversationNotFoundError()
            # Keep only the most recent messages so the prompt fits in the
            # context window (-1 leaves room for the new user message).
            history = await uow.conversations.recent_messages(
                conversation_id, self.settings.max_history_messages - 1
            )
        # Only the final answers are sent back to the model, not the stored
        # "thinking": reasoning from previous turns is not useful context
        # and would waste a lot of tokens.
        prompt = [{"role": m.role, "content": m.content} for m in history]
        prompt.append({"role": "user", "content": message})

        return ChatContext(
            conversation_id=conversation.id,
            user_id=user_id,
            is_new=False,
            title=conversation.title,
            # Continue with the model of the latest answer unless another
            # one was picked in the menu.
            model=await self._resolve_model(model, conversation.model),
            user_message=message,
            user_created_at=now,
            prompt=prompt,
        )

    async def stream_reply(self, ctx: ChatContext) -> AsyncIterator[str]:
        """Stream the model's answer as NDJSON events, then persist the exchange."""
        yield to_event(
            "conversation", id=ctx.conversation_id, title=ctx.title, is_new=ctx.is_new, model=ctx.model
        )

        thinking_parts: list[str] = []
        content_parts: list[str] = []
        token_count: int | None = None
        generation_ms: int | None = None

        # --- 1. Relay the model's answer ---------------------------------------
        try:
            async for chunk in self.engine.stream_chat(ctx.model, ctx.prompt, self.settings.num_ctx):
                if chunk.thinking:
                    thinking_parts.append(chunk.thinking)
                    yield to_event("thinking", text=chunk.thinking)
                if chunk.content:
                    content_parts.append(chunk.content)
                    yield to_event("content", text=chunk.content)
                if chunk.done:
                    token_count = chunk.token_count
                    generation_ms = chunk.total_ms
        except AIEngineError as exc:
            # Expected failure: tell the user, persist nothing.
            logger.warning("Generation failed for conversation %s: %s", ctx.conversation_id, exc)
            yield to_event("error", text=str(exc))
            return

        # --- 2. Persist the whole exchange atomically --------------------------
        try:
            async with self.uow_factory() as uow:
                # One unit of work = one transaction: COMMITted when the
                # block exits normally, ROLLed BACK on any exception.
                repo = uow.conversations
                if ctx.is_new:
                    repo.add_conversation(
                        ctx.conversation_id,
                        ctx.user_id,
                        ctx.title,
                        ctx.model,
                        created_at=ctx.user_created_at,
                    )
                else:
                    await repo.touch(ctx.conversation_id, ctx.user_id, model=ctx.model)
                repo.add_message(
                    ctx.conversation_id, "user", ctx.user_message, created_at=ctx.user_created_at
                )
                answer = repo.add_message(
                    ctx.conversation_id,
                    "assistant",
                    "".join(content_parts),
                    created_at=datetime.now(UTC),
                    thinking="".join(thinking_parts) or None,
                    model=ctx.model,
                    token_count=token_count,
                    generation_ms=generation_ms,
                )
                # The id is generated in Python by the repository: known
                # before the INSERT is even sent.
                message_id = answer.id
        except PersistenceError:
            # logger.exception records the full stack trace in the server
            # logs, but the browser only gets a generic message: internal
            # details (table names, SQL) must never be exposed to clients.
            logger.exception("Could not save exchange for conversation %s", ctx.conversation_id)
            yield to_event("error", text="The answer was generated but could not be saved.")
            return

        yield to_event(
            "done",
            message_id=message_id,
            model=ctx.model,
            token_count=token_count,
            generation_ms=generation_ms,
        )


class ConversationService:
    """The saved conversations of a user: list, read, delete."""

    def __init__(self, uow_factory: ChatUnitOfWorkFactory) -> None:
        self.uow_factory = uow_factory

    async def list_recent(self, user_id: uuid.UUID, limit: int) -> list[Conversation]:
        """The user's conversations, most recently updated first."""
        async with self.uow_factory() as uow:
            return await uow.conversations.list_recent(user_id, limit)

    async def get(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> Conversation:
        """One of the user's conversations with all its messages.

        Raises ConversationNotFoundError (unknown id, or someone else's).
        """
        async with self.uow_factory() as uow:
            conversation = await uow.conversations.get_with_messages(conversation_id, user_id)
        if conversation is None:
            raise ConversationNotFoundError()
        return conversation

    async def delete(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> None:
        """Delete one of the user's conversations and its messages.

        Raises ConversationNotFoundError (unknown id, or someone else's).
        """
        async with self.uow_factory() as uow:
            deleted = await uow.conversations.delete(conversation_id, user_id)
        if not deleted:
            raise ConversationNotFoundError()
