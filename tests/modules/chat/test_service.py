"""Unit tests of ChatService and ConversationService, WITHOUT database nor GPU (v0.7).

Both ports of the chat module are replaced by in-memory fakes:

- ``ChatModel`` (the AI engine) by ``FakeOllama`` (tests/conftest.py);
- ``ChatUnitOfWork`` by ``FakeChatUnitOfWork`` below, whose "COMMIT" can
  be made to fail on demand.

The last point is the interesting one: "the answer was generated, but the
database refused to save it" could not be provoked reliably with the real
PostgreSQL. With a fake unit of work it is one boolean, and the test checks
the promise of the module docstring: nothing half-saved, a clean error
event for the user.
"""

import json
import uuid
from datetime import UTC, datetime

import pytest

from app.core.config import get_settings
from app.core.db import PersistenceError
from app.modules.chat.catalog import ModelCatalog
from app.modules.chat.errors import (
    AIEngineError,
    ConversationNotFoundError,
    MessageTooLongError,
    UnknownModelError,
)
from app.modules.chat.models import Conversation, Message
from app.modules.chat.service import ChatService, ConversationService
from tests.conftest import FakeOllama

ALICE = uuid.uuid4()
BOB = uuid.uuid4()


# --- In-memory fakes of the ports ----------------------------------------------------
class FakeChatStore:
    """The "database": committed conversations and messages."""

    def __init__(self) -> None:
        self.conversations: dict[uuid.UUID, Conversation] = {}
        self.messages: list[Message] = []
        self.fail_commit = False  # simulate PostgreSQL refusing the COMMIT


class FakeConversationRepository:
    """Implements ports.ConversationRepository. Writes are STAGED (a list of
    actions) and only applied if the unit of work commits."""

    def __init__(self, store: FakeChatStore, staged: list) -> None:
        self.store = store
        self.staged = staged

    async def list_recent(self, user_id, limit=50):
        mine = [c for c in self.store.conversations.values() if c.user_id == user_id]
        return sorted(mine, key=lambda c: c.updated_at, reverse=True)[:limit]

    async def get(self, conversation_id, user_id):
        conversation = self.store.conversations.get(conversation_id)
        return conversation if conversation is not None and conversation.user_id == user_id else None

    async def get_with_messages(self, conversation_id, user_id):
        return await self.get(conversation_id, user_id)

    async def recent_messages(self, conversation_id, limit):
        mine = [m for m in self.store.messages if m.conversation_id == conversation_id]
        return sorted(mine, key=lambda m: m.created_at)[-limit:]

    def add_conversation(self, conversation_id, user_id, title, model, *, created_at):
        conversation = Conversation(
            id=conversation_id,
            user_id=user_id,
            title=title,
            model=model,
            created_at=created_at,
            updated_at=created_at,
        )
        self.staged.append(lambda: self.store.conversations.__setitem__(conversation_id, conversation))
        return conversation

    def add_message(self, conversation_id, role, content, *, created_at, **extra):
        message = Message(
            id=uuid.uuid4(),
            conversation_id=conversation_id,
            role=role,
            content=content,
            created_at=created_at,
            **extra,
        )
        self.staged.append(lambda: self.store.messages.append(message))
        return message

    async def touch(self, conversation_id, user_id, *, model):
        def apply():
            conversation = self.store.conversations[conversation_id]
            conversation.model = model
            conversation.updated_at = datetime.now(UTC)

        self.staged.append(apply)

    async def delete(self, conversation_id, user_id):
        if await self.get(conversation_id, user_id) is None:
            return False

        def apply():
            del self.store.conversations[conversation_id]
            self.store.messages[:] = [m for m in self.store.messages if m.conversation_id != conversation_id]

        self.staged.append(apply)
        return True


class FakeChatUnitOfWork:
    """Implements ports.ChatUnitOfWork: all or nothing, like a transaction."""

    def __init__(self, store: FakeChatStore) -> None:
        self.store = store
        self.staged: list = []

    async def __aenter__(self):
        self.conversations = FakeConversationRepository(self.store, self.staged)
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        if exc is not None:
            return  # ROLLBACK
        if self.store.fail_commit:
            raise PersistenceError("OperationalError")  # what SqlUnitOfWork raises
        for action in self.staged:
            action()


@pytest.fixture
def store() -> FakeChatStore:
    return FakeChatStore()


@pytest.fixture
def engine() -> FakeOllama:
    return FakeOllama()


def make_service(store, engine, **settings_changes) -> ChatService:
    settings = get_settings().model_copy(update=settings_changes)
    return ChatService(
        engine=engine,
        uow_factory=lambda: FakeChatUnitOfWork(store),
        settings=settings,
        catalog=ModelCatalog(engine, default_model=settings.model),
    )


async def exchange(service: ChatService, user_id, message, conversation_id=None, model=None) -> list[dict]:
    """prepare() then consume the whole stream, as the HTTP route does."""
    ctx = await service.prepare(user_id, conversation_id, message, model)
    return [json.loads(line) async for line in service.stream_reply(ctx)]


# --- ChatService ------------------------------------------------------------------------
async def test_new_conversation_is_saved_in_one_go(store, engine):
    """T-CSRV-01: a first message streams the answer, then saves the
    conversation and both messages together; the message id is known."""
    events = await exchange(make_service(store, engine), ALICE, "Hello")

    assert [e["type"] for e in events] == ["conversation", "thinking", "content", "content", "done"]
    assert len(store.conversations) == 1
    conversation = next(iter(store.conversations.values()))
    assert conversation.user_id == ALICE and conversation.title == "Hello"
    assert [(m.role, m.content) for m in store.messages] == [
        ("user", "Hello"),
        ("assistant", "Hello Killian!"),
    ]
    assert events[-1]["message_id"] == str(store.messages[1].id)


async def test_failed_commit_saves_nothing_and_says_so(store, engine):
    """T-CSRV-02: the answer was generated but the database refused it: the
    user gets an error event (no internal detail) and nothing is half-saved."""
    store.fail_commit = True

    events = await exchange(make_service(store, engine), ALICE, "Hello")

    assert events[-1] == {"type": "error", "text": "The answer was generated but could not be saved."}
    assert "done" not in [e["type"] for e in events]
    assert store.conversations == {} and store.messages == []


async def test_engine_failure_saves_nothing(store, engine):
    """T-CSRV-03: the AI engine fails mid-answer: error event, no question
    without answer in the database."""
    engine.error = AIEngineError("Ollama error: out of memory")

    events = await exchange(make_service(store, engine), ALICE, "Hello")

    assert events[-1] == {"type": "error", "text": "Ollama error: out of memory"}
    assert store.conversations == {} and store.messages == []


async def test_history_is_truncated_and_thinking_is_not_resent(store, engine):
    """T-CSRV-04: only the last max_history_messages - 1 messages are sent
    back, without the stored reasoning."""
    service = make_service(store, engine, max_history_messages=3)
    first = await exchange(service, ALICE, "one")
    conversation_id = uuid.UUID(first[0]["id"])
    await exchange(service, ALICE, "two", conversation_id)

    await exchange(service, ALICE, "three", conversation_id)

    sent = engine.calls[-1]["messages"]
    assert sent == [
        {"role": "user", "content": "two"},
        {"role": "assistant", "content": "Hello Killian!"},
        {"role": "user", "content": "three"},
    ]


async def test_prepare_refuses_before_touching_anything(store, engine):
    """T-CSRV-05: too long a message, someone else's conversation, or a model
    that is not installed are refused before the AI engine is called."""
    service = make_service(store, engine, max_message_length=10)
    alice_chat = uuid.UUID((await exchange(service, ALICE, "short"))[0]["id"])
    calls = len(engine.calls)

    with pytest.raises(MessageTooLongError, match="max 10 characters"):
        await service.prepare(ALICE, None, "x" * 11)
    with pytest.raises(ConversationNotFoundError):
        await service.prepare(BOB, alice_chat, "hi")
    with pytest.raises(UnknownModelError):
        await service.prepare(ALICE, None, "hi", model="not-installed:1b")
    assert len(engine.calls) == calls


# --- ConversationService -------------------------------------------------------------------
async def test_conversations_are_private(store, engine):
    """T-CSRV-06: list, read and delete only ever see the caller's conversations."""
    alice_chat = uuid.UUID((await exchange(make_service(store, engine), ALICE, "mine"))[0]["id"])
    conversations = ConversationService(uow_factory=lambda: FakeChatUnitOfWork(store))

    assert [c.id for c in await conversations.list_recent(ALICE, 50)] == [alice_chat]
    assert await conversations.list_recent(BOB, 50) == []
    with pytest.raises(ConversationNotFoundError):
        await conversations.get(BOB, alice_chat)
    with pytest.raises(ConversationNotFoundError):
        await conversations.delete(BOB, alice_chat)

    await conversations.delete(ALICE, alice_chat)
    assert store.conversations == {} and store.messages == []
