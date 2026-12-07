"""Database connection layer and the Unit of Work.

We use SQLAlchemy 2 in *async* mode with the ``asyncpg`` driver. FastAPI is
an asynchronous framework (one event loop serves many requests at the same
time): a blocking database call would freeze every other request while it
waits for PostgreSQL. With ``async``/``await`` the event loop keeps serving
other clients while a query is in flight.

Key objects:
- the *engine* (``get_engine()``): owns the *connection pool* (a set of
  already-open TCP connections to PostgreSQL that are reused, because
  opening a connection is expensive);
- the *session factory* (``get_session_factory()``): produces
  ``AsyncSession`` objects. A session is a short-lived "unit of work": it
  tracks the objects you load/create and sends them to the database inside
  a transaction;
- ``SqlUnitOfWork``: one business operation = one transaction, with the
  repositories that work inside it (see its docstring).

Created on first use, not at import time (v0.7)
------------------------------------------------
Until v0.6 the engine was built when this module was imported. Importing
any module of the application then required a valid configuration and
opened a connection pool, even for a script that never touches the
database. ``get_engine()`` now builds it the first time it is needed and
caches it (``functools.cache``): same single pool, no side effect at import.
The application's lifespan disposes of it at shutdown (``dispose_engine``).

This module is part of ``app.core``: it knows nothing about the feature
modules. Each module declares its tables on ``Base`` and its own unit of
work as a subclass of ``SqlUnitOfWork``.
"""

import functools
from collections.abc import AsyncIterator
from types import TracebackType
from typing import Self

from sqlalchemy import ColumnElement, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings

# SQLSTATE of a UNIQUE violation (PostgreSQL error code 23505).
_UNIQUE_VIOLATION = "23505"


class Base(DeclarativeBase):
    """Parent class of every ORM model, whatever module it lives in.

    SQLAlchemy collects all subclasses in ``Base.metadata``; Alembic reads
    this metadata to compare the Python models with the real database
    (``migrations/env.py`` imports the models of every module for that).
    """


# --- Engine and sessions -------------------------------------------------------
@functools.cache
def get_engine() -> AsyncEngine:
    """The application's engine (and connection pool), created on first use."""
    settings = get_settings()
    return create_async_engine(
        settings.database_url,
        echo=settings.sql_echo,
        # Check that a pooled connection is still alive before handing it out
        # (PostgreSQL may have been restarted in the meantime).
        pool_pre_ping=True,
    )


@functools.cache
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """The factory of ``AsyncSession`` objects bound to the engine."""
    return async_sessionmaker(
        get_engine(),
        # Keep attribute values readable after commit(); otherwise SQLAlchemy
        # would try to reload them lazily, which is not allowed in async code.
        # It is also what lets a service use an object loaded by one unit of
        # work after that unit of work has ended.
        expire_on_commit=False,
    )


async def dispose_engine() -> None:
    """Close every pooled connection (application shutdown), if any was opened."""
    if get_engine.cache_info().currsize:
        await get_engine().dispose()


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency that provides one session per HTTP request.

    Since v0.7 the routes no longer use it (the services open their own
    units of work); it remains for the health check and for tests.
    The ``async with`` block guarantees the session (and its connection) is
    returned to the pool when the request ends, even if an exception occurs.
    """
    async with get_session_factory()() as session:
        yield session


async def ping_database() -> bool:
    """Is PostgreSQL reachable? (cheapest possible query, for the health check)"""
    try:
        async with get_session_factory()() as session:
            await session.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError):
        return False
    return True


# --- Errors the business layer may need to react to ------------------------------
class PersistenceError(Exception):
    """The database refused or failed to save a change (details are in the logs).

    Services catch this class instead of SQLAlchemy's exceptions, so that
    they never import SQLAlchemy themselves.
    """


class UniqueViolationError(PersistenceError):
    """A UNIQUE constraint refused the change: the value is already taken.

    Raised when two requests race for the same value: both pass the
    service's check, and the database stops the second one.
    """

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail

    def involves(self, constraint_name: str) -> bool:
        """Was it this constraint (e.g. ``uq_users_username``)?"""
        return constraint_name in self.detail


def _translate(exc: SQLAlchemyError) -> PersistenceError:
    if isinstance(exc, IntegrityError) and getattr(exc.orig, "sqlstate", None) == _UNIQUE_VIOLATION:
        return UniqueViolationError(str(exc.orig))
    return PersistenceError(type(exc).__name__)


# --- Unit of Work ----------------------------------------------------------------
class SqlUnitOfWork:
    """One business operation = one transaction (Unit of Work pattern).

    Martin Fowler, *Patterns of Enterprise Application Architecture*: "a
    Unit of Work keeps track of everything you do during a business
    transaction that can affect the database". In practice::

        async with uow_factory() as uow:       # opens a session + BEGIN
            folder = await uow.folders.get(...)
            uow.folders.add(...)
        # block ended normally  -> COMMIT
        # block raised          -> ROLLBACK, the exception goes on

    Why it exists: before v0.7 every service method received the request's
    ``AsyncSession``, created its repositories by hand and wrote
    ``async with session.begin()`` itself. The services therefore depended
    on SQLAlchemy, and could not be tested without PostgreSQL. A service now
    only receives a *factory* of units of work: in production it opens a
    real transaction, in a unit test it is an in-memory fake.

    Subclasses (one per module) create their repositories in ``_bind``, all
    on the same session, hence inside the same transaction.

    Errors: a SQLAlchemy error raised inside the block or by the COMMIT is
    translated into ``PersistenceError`` (or ``UniqueViolationError``), so
    the business layer never sees SQLAlchemy's classes. The original error
    stays attached as ``__cause__`` for the logs.
    """

    session: AsyncSession

    def _bind(self, session: AsyncSession) -> None:
        """Create the module's repositories on ``session`` (overridden)."""

    async def __aenter__(self) -> Self:
        self.session = get_session_factory()()
        self._bind(self.session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        try:
            if exc is None:
                try:
                    await self.session.commit()
                except SQLAlchemyError as commit_error:
                    await self.session.rollback()
                    raise _translate(commit_error) from commit_error
            else:
                await self.session.rollback()
                if isinstance(exc, SQLAlchemyError):
                    raise _translate(exc) from exc
        finally:
            await self.session.close()


# --- Small SQL helpers shared by the modules ---------------------------------------
def eq_or_is_null(column, value) -> ColumnElement[bool]:
    """SQL condition "``column`` equals ``value``", where None means NULL.

    Used for "the folder ``folder_id``, or the root of the cloud when it is
    None". In SQL, ``column = NULL`` is never true: the root needs
    ``IS NULL``. SQLAlchemy already turns ``column == None`` into ``IS
    NULL`` by itself (a mutation test confirmed it), but only for a literal
    None: the rule is spelled out here so it stays visible, and correct if
    the value ever becomes a bound parameter. ``IS NOT DISTINCT FROM`` would
    handle both cases in one expression, but PostgreSQL cannot use an index
    for it.
    """
    return column.is_(None) if value is None else column == value
