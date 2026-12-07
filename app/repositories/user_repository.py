"""Data access layer for user accounts (Repository pattern).

Like the other repositories: SQLAlchemy expressions only (parameterised
statements, no SQL injection possible), and NO commit: the service layer
decides where each transaction begins and ends.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import LOCKED_PASSWORD_HASH, User


class UserRepository:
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
        """Stage a new account; it is INSERTed at the next flush / commit."""
        self.session.add(user)
