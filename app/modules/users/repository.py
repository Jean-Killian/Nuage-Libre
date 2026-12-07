"""Data access for user accounts: the SQL adapter of the users module's ports.

Repository pattern: the only place that queries the ``users`` table.
SQLAlchemy expressions only (parameterised statements, no SQL injection
possible), and NO commit: a repository works inside the transaction of the
unit of work that created it (``SqlUsersUnitOfWork`` below), and the service
decides where each unit of work begins and ends.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import SqlUnitOfWork
from app.modules.users.models import LOCKED_PASSWORD_HASH, User


class SqlUserRepository:
    """Implements ``ports.UserRepository`` with SQLAlchemy."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: uuid.UUID) -> User | None:
        """The account with this id, or None (primary key lookup)."""
        return await self.session.get(User, user_id)

    async def get_by_username(self, username: str) -> User | None:
        """The account with this (already normalised) username, or None.

        Answered by the index of the UNIQUE constraint uq_users_username.
        """
        return await self.session.scalar(select(User).where(User.username == username))

    async def list_all(self) -> list[User]:
        """Every account, administrators first, then by username.

        No pagination: Nuage Libre is a family / small-team cloud (a few
        accounts). ``role = 'admin'`` is false < true when sorted, hence DESC.
        """
        stmt = select(User).order_by((User.role == "admin").desc(), User.username)
        return list(await self.session.scalars(stmt))

    async def count_usable_admins(self) -> int:
        """Number of administrators able to sign in: active, with a real password.

        Zero means nobody can manage the application (fresh installation,
        or the upgrade from v0.5 where the Ghost User has a locked
        password): the initial administrator must then be created.
        """
        stmt = (
            select(func.count())
            .select_from(User)
            .where(
                User.role == "admin",
                User.is_active.is_(True),
                User.password_hash != LOCKED_PASSWORD_HASH,
            )
        )
        return await self.session.scalar(stmt)

    def add(self, user: User) -> None:
        """Stage a new account (INSERTed at the next flush / commit), or
        attach an account loaded by an earlier unit of work, so that the
        changes made to it are saved (UPDATE) by this one."""
        self.session.add(user)

    async def reload(self, user: User) -> None:
        """Send the pending INSERT/UPDATE now (still inside the transaction)
        and read the row back, e.g. ``created_at``, filled by PostgreSQL
        (server default). A UNIQUE violation surfaces here, inside the unit
        of work, which translates it (app.core.db.UniqueViolationError)."""
        await self.session.flush()
        await self.session.refresh(user)


class SqlUsersUnitOfWork(SqlUnitOfWork):
    """Implements ``ports.UsersUnitOfWork``: one transaction, one repository."""

    users: SqlUserRepository

    def _bind(self, session: AsyncSession) -> None:
        self.users = SqlUserRepository(session)
