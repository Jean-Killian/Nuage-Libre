"""What the users service needs from the outside world (ports).

A *port* is an interface written from the point of view of the business
logic: "I need something that can find an account by its username", without
saying how. ``typing.Protocol`` describes it as a list of methods; any class
that has these methods fits, without inheriting from anything (structural
typing, "duck typing checked by the type checker").

- In production, ``repository.SqlUsersUnitOfWork`` fits: SQL in PostgreSQL.
- In a unit test, a small in-memory class fits just as well, so the service
  can be tested without a database.

This is the "D" of SOLID (Dependency Inversion Principle): the business
logic does not depend on the database; both depend on this abstraction.
"""

import uuid
from collections.abc import Callable
from types import TracebackType
from typing import Protocol, Self

from app.modules.users.models import User


class UserRepository(Protocol):
    async def get(self, user_id: uuid.UUID) -> User | None:
        """The account with this id, or None."""
        ...

    async def get_by_username(self, username: str) -> User | None:
        """The account with this (already normalised) username, or None."""
        ...

    async def list_all(self) -> list[User]:
        """Every account, administrators first, then by username."""
        ...

    async def count_usable_admins(self) -> int:
        """Number of administrators able to sign in (active, real password)."""
        ...

    def add(self, user: User) -> None:
        """Stage a new account, or attach a known one to save its changes."""
        ...

    async def reload(self, user: User) -> None:
        """Send the pending changes now and read back the values the
        database computed itself (e.g. ``created_at``)."""
        ...


class UsersUnitOfWork(Protocol):
    """One transaction over the users table (see app.core.db.SqlUnitOfWork)."""

    users: UserRepository

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...


# What the service receives: something that opens a new unit of work.
UsersUnitOfWorkFactory = Callable[[], UsersUnitOfWork]
