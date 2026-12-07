"""Shared test fixtures (pytest loads this file automatically).

Test strategy
-------------
- Integration tests: requests go through the real FastAPI app, the real
  service and repository layers, and a real PostgreSQL database
  (``nuage_libre_test``, separate from the real data).
- The only thing replaced is the AI engine (Ollama), by ``FakeOllama``,
  which fits the chat module's ``ChatModel`` port: tests run without a GPU,
  in milliseconds, and always get the same answer (deterministic).
- Unit tests of the services (tests/modules/*/test_service.py) go further:
  in-memory fakes of the units of work, no database at all.
- Uploaded files go to a temporary folder created for the test session,
  never to the real storage folder on the Lexar disk.
- Every test starts with empty tables and an empty storage folder, so tests
  never depend on each other.
- Authentication is NOT bypassed: the ``client`` fixture sends a real
  signed session token (``Authorization: Bearer``) for the seed account
  (the former Ghost User, administrator after the startup bootstrap), and
  ``act_as`` switches to another account's token. Every request therefore
  goes through ``app.modules.users.get_current_user`` exactly as in
  production.
  Tokens are signed with a random key generated for the test session, so
  a token produced by the tests is worthless against the real server.

Run:  uv run pytest -v
"""

import json
import os
import secrets
import shutil
import tempfile
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
_env = dotenv_values(ROOT / ".env")

# IMPORTANT: this must run BEFORE any "app" module is imported: the settings
# (app/core/config.py) are read once and cached, and the database engine
# (app/core/db.py) is built from them. We point the application at the test
# database, never the real one.
TEST_DB_URL = os.environ.get("NUAGE_TEST_DATABASE_URL") or _env.get("NUAGE_TEST_DATABASE_URL")
TEST_MIGRATION_URL = os.environ.get("NUAGE_TEST_MIGRATION_DATABASE_URL") or _env.get(
    "NUAGE_TEST_MIGRATION_DATABASE_URL"
)
if not TEST_DB_URL or not TEST_MIGRATION_URL:
    raise RuntimeError("Set NUAGE_TEST_DATABASE_URL and NUAGE_TEST_MIGRATION_DATABASE_URL (see .env.example)")
if not TEST_DB_URL.rsplit("/", 1)[-1].endswith("_test"):
    # Safety net: refuse to run (and wipe tables) on a non-test database.
    raise RuntimeError(f"Refusing to run tests on a database not ending in '_test': {TEST_DB_URL}")
os.environ["NUAGE_DATABASE_URL"] = TEST_DB_URL
# Same idea for the private cloud: a fresh temporary folder (removed at the
# end of the session), so tests can never write to, or wipe, real files.
TEST_STORAGE_DIR = Path(tempfile.mkdtemp(prefix="nuage-libre-test-storage-"))
os.environ["NUAGE_STORAGE_DIR"] = str(TEST_STORAGE_DIR)
# A signing key of the test session only (environment variables win over
# .env): the real key of .env is never used, and tests never need it.
os.environ["NUAGE_SECRET_KEY"] = secrets.token_urlsafe(48)

import httpx  # noqa: E402  (imports below must come after the environment setup)
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.db import get_engine  # noqa: E402
from app.core.security.passwords import hash_password  # noqa: E402
from app.core.security.tokens import create_access_token  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.chat.deps import get_chat_model  # noqa: E402
from app.modules.chat.errors import AIEngineError  # noqa: E402
from app.modules.chat.ports import ChatChunk, ModelInfo  # noqa: E402
from app.modules.users.current_user import GHOST_USER_ID, GHOST_USERNAME, get_current_user_id  # noqa: E402
from app.modules.users.models import LOCKED_PASSWORD_HASH  # noqa: E402


class FakeOllama:
    """Stand-in for OllamaClient: it fits the same ``ChatModel`` port.

    - ``chunks``: what the "model" will stream back.
    - ``error``: if set, ``stream_chat`` raises it (simulates the engine down / OOM).
    - ``calls``: every prompt received, so tests can check what was sent.
    """

    def __init__(self) -> None:
        self.chunks = [
            ChatChunk(thinking="Let me think."),
            ChatChunk(content="Hello "),
            ChatChunk(content="Killian!"),
            ChatChunk(done=True, token_count=3, total_ms=150),
        ]
        self.error: AIEngineError | None = None
        self.calls: list[dict] = []
        # Installed models: the configured default, a small one, and an
        # embedding-only model that must never appear in the chat menu.
        self.models = [
            ModelInfo(
                get_settings().model, 17_000_000_000, "qwen35", "26.9B", "Q4_K_M", ("completion", "thinking")
            ),
            ModelInfo("qwen3:4b", 2_500_000_000, "qwen3", "4.0B", "Q4_K_M", ("completion", "thinking")),
            ModelInfo("nomic-embed-text:latest", 270_000_000, "nomic-bert", "137M", "F16", ("embedding",)),
        ]

    async def list_models(self) -> list[ModelInfo]:
        if self.error:
            raise self.error
        return self.models

    async def version(self) -> str:
        return "fake-1.0"

    async def stream_chat(self, model, messages, num_ctx):
        self.calls.append({"model": model, "messages": messages, "num_ctx": num_ctx})
        if self.error:
            raise self.error
        for chunk in self.chunks:
            yield chunk


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    """Create/upgrade the test schema once, with the real Alembic migrations.

    Running the migrations (rather than Base.metadata.create_all) also tests
    that the migration scripts themselves are correct.
    """
    os.environ["ALEMBIC_DATABASE_URL"] = TEST_MIGRATION_URL
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    yield
    shutil.rmtree(TEST_STORAGE_DIR, ignore_errors=True)


@pytest.fixture(autouse=True)
async def clean_tables():
    """Reset the database before each test.

    Order matters because of the foreign keys: files first (ON DELETE
    RESTRICT would refuse to delete their owner or their folder), then
    folders (sub-folders follow by CASCADE), then conversations (messages
    follow by CASCADE), then every user except the Ghost User, who is part
    of the schema (seeded by the migrations). The Ghost User itself is put
    back in the state the migrations leave it in (locked administrator),
    since the bootstrap tests claim it.
    """
    async with get_engine().begin() as conn:
        await conn.execute(text("DELETE FROM files"))
        await conn.execute(text("DELETE FROM folders"))
        await conn.execute(text("DELETE FROM conversations"))
        await conn.execute(text("DELETE FROM users WHERE id <> :ghost"), {"ghost": GHOST_USER_ID})
        await conn.execute(
            text(
                "UPDATE users SET username = :name, display_name = :name, password_hash = :locked, "
                "role = 'admin', is_active = true, token_version = 0 WHERE id = :ghost"
            ),
            {"name": GHOST_USERNAME, "locked": LOCKED_PASSWORD_HASH, "ghost": GHOST_USER_ID},
        )
    yield


@pytest.fixture(autouse=True)
def clean_storage():
    """Empty the temporary storage folder before each test (a plain, sync
    fixture: blocking file operations do not belong in async code)."""
    for child in TEST_STORAGE_DIR.iterdir():
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    yield


@pytest.fixture
def fake_ollama():
    fake = FakeOllama()
    app.dependency_overrides[get_chat_model] = lambda: fake
    yield fake
    app.dependency_overrides.clear()


@pytest.fixture
def override_settings():
    """Change settings for one test: ``override_settings(max_history_messages=3)``."""

    def _override(**changes):
        settings = get_settings().model_copy(update=changes)
        app.dependency_overrides[get_settings] = lambda: settings
        return settings

    yield _override
    app.dependency_overrides.pop(get_settings, None)


def bearer(user_id, token_version: int = 0) -> dict[str, str]:
    """Authorization header carrying a valid session token for ``user_id``."""
    token = create_access_token(user_id, token_version, get_settings())
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def anonymous_client(fake_ollama):
    """HTTP client calling the app in-process (no network, no running
    server), WITHOUT any credentials: what a visitor who is not signed in sends."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
async def client(fake_ollama):
    """HTTP client signed in as the seed account (the former Ghost User,
    an administrator): what the existing tests of every feature use."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", headers=bearer(GHOST_USER_ID)
    ) as c:
        yield c


def parse_events(response: httpx.Response) -> list[dict]:
    """Split an NDJSON response body into a list of event dicts."""
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


@pytest.fixture
def act_as(client):
    """Make ``client`` sign in as another account: ``act_as(user_id)``.

    It replaces the client's session token with a real, signed token of
    that account: the request goes through the complete authentication
    (signature, account lookup, active flag, token version), not around it.
    """

    def _act_as(user_id, token_version: int = 0):
        client.headers.update(bearer(user_id, token_version))

    return _act_as


@pytest.fixture
def override_user_id():
    """Bypass authentication and force the id the routes receive.

    Only for the rare test that needs an id NO account has (a real token
    of a missing account is refused with 401 by get_current_user).
    """

    def _override(user_id):
        app.dependency_overrides[get_current_user_id] = lambda: user_id

    yield _override
    app.dependency_overrides.pop(get_current_user_id, None)


async def create_user(
    username: str, *, role: str = "user", password: str | None = None, display_name: str | None = None
):
    """Insert an account directly in the database and return its id.

    Without ``password`` the account is locked (it can still be used with
    ``act_as``, which needs no password): hashing with Argon2 costs tens of
    milliseconds, only the login tests pay for it.
    """
    password_hash = await hash_password(password) if password else LOCKED_PASSWORD_HASH
    async with get_engine().begin() as conn:
        return await conn.scalar(
            text(
                "INSERT INTO users (username, display_name, password_hash, role) "
                "VALUES (:name, :display, :hash, :role) RETURNING id"
            ),
            {"name": username, "display": display_name or username, "hash": password_hash, "role": role},
        )


async def upload(client, content: bytes = b"hello cloud", name: str = "notes.txt", folder_id=None, **headers):
    """Upload ``content`` the way the web UI does (raw body + X-File-Name),
    at the root of the cloud or into ``folder_id``."""
    from urllib.parse import quote

    return await client.post(
        "/api/files",
        content=content,
        params={"folder_id": str(folder_id)} if folder_id else None,
        headers={"Content-Type": "application/octet-stream", "X-File-Name": quote(name), **headers},
    )


async def create_folder(client, name: str, parent_id=None, **extra):
    """Create a folder through the API and return the response."""
    body = {"name": name, "parent_id": str(parent_id) if parent_id else None, **extra}
    return await client.post("/api/folders", json=body)
