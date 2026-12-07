"""Tests of the shared core (app/core): domain errors and the Unit of Work (v0.7).

- The single handler of domain errors (app/core/error_handlers.py) is
  tested on a tiny throw-away FastAPI application: it must produce exactly
  the answer shape the web interface already reads.
- SqlUnitOfWork (app/core/db.py) is tested against the real test database:
  COMMIT on success, ROLLBACK on error, and SQLAlchemy errors translated so
  that the services never see SQLAlchemy's classes.
"""

import uuid

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text

from app.core.db import PersistenceError, SqlUnitOfWork, UniqueViolationError, get_engine
from app.core.error_handlers import register_error_handlers
from app.core.errors import ConflictError, NotFoundError, UnauthorizedError
from app.modules.users import GHOST_USER_ID
from app.modules.users.models import LOCKED_PASSWORD_HASH, User
from app.modules.users.repository import SqlUsersUnitOfWork


# --- Domain errors -> HTTP ----------------------------------------------------------------
@pytest.fixture
async def tiny_client():
    tiny = FastAPI()
    register_error_handlers(tiny)

    @tiny.get("/missing")
    async def missing():
        raise NotFoundError("Folder not found.")

    @tiny.get("/taken")
    async def taken():
        raise ConflictError("A folder with this name already exists here.")

    @tiny.get("/signin")
    async def signin():
        raise UnauthorizedError("Invalid username or password.")

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=tiny), base_url="http://test") as c:
        yield c


async def test_domain_errors_become_their_http_answer(tiny_client):
    """T-CORE-01: status of the class, {"detail": message} (same shape as
    FastAPI's HTTPException), and the extra headers a 401 needs."""
    missing = await tiny_client.get("/missing")
    taken = await tiny_client.get("/taken")
    signin = await tiny_client.get("/signin")

    assert (missing.status_code, missing.json()) == (404, {"detail": "Folder not found."})
    assert (taken.status_code, taken.json()) == (
        409,
        {"detail": "A folder with this name already exists here."},
    )
    assert signin.status_code == 401
    assert signin.headers["WWW-Authenticate"] == "Bearer"


# --- Unit of Work ---------------------------------------------------------------------------
def new_user(username: str) -> User:
    return User(
        id=uuid.uuid4(),
        username=username,
        display_name=username,
        password_hash=LOCKED_PASSWORD_HASH,
        role="user",
        is_active=True,
        token_version=0,
    )


async def count_users(username: str) -> int:
    async with get_engine().connect() as conn:
        return await conn.scalar(text("SELECT count(*) FROM users WHERE username = :u"), {"u": username})


async def test_unit_of_work_commits_or_rolls_back():
    """T-CORE-02: a block that ends normally is COMMITted; a block that
    raises is ROLLed BACK, and the exception goes on."""
    async with SqlUsersUnitOfWork() as uow:
        uow.users.add(new_user("committed"))

    with pytest.raises(RuntimeError, match="business rule broken"):
        async with SqlUsersUnitOfWork() as uow:
            user = new_user("rolled_back")
            uow.users.add(user)
            await uow.users.reload(user)  # the INSERT really reached PostgreSQL...
            raise RuntimeError("business rule broken")  # ...and is cancelled now

    assert await count_users("committed") == 1
    assert await count_users("rolled_back") == 0


async def test_unique_violation_is_translated():
    """T-CORE-03: a UNIQUE constraint refusing the change surfaces as
    UniqueViolationError, which says which constraint it was."""
    async with get_engine().connect() as conn:
        ghost_name = await conn.scalar(
            text("SELECT username FROM users WHERE id = :id"), {"id": GHOST_USER_ID}
        )

    with pytest.raises(UniqueViolationError) as caught:
        async with SqlUsersUnitOfWork() as uow:
            uow.users.add(new_user(ghost_name))

    assert caught.value.involves("uq_users_username")
    assert not caught.value.involves("uq_folders_user_id_parent_id_name")


async def test_other_database_errors_are_translated_too():
    """T-CORE-04: any other SQLAlchemy error becomes a PersistenceError
    (the base class the services catch), with the original as its cause."""
    with pytest.raises(PersistenceError) as caught:
        async with SqlUnitOfWork() as uow:
            await uow.session.execute(text("SELECT * FROM no_such_table"))

    assert not isinstance(caught.value, UniqueViolationError)
    assert caught.value.__cause__ is not None
