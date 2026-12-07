"""What the folders service needs from the outside world (ports).

See ``app/modules/users/ports.py`` for what a port is and why it exists.
Implemented in production by ``repository.SqlFoldersUnitOfWork``, and in the
unit tests by an in-memory fake (tests/modules/folders/test_service.py).
"""

import uuid
from collections.abc import Callable
from datetime import datetime
from types import TracebackType
from typing import Protocol, Self

from app.modules.folders.models import Folder


class FolderRepository(Protocol):
    async def get_for_user(self, folder_id: uuid.UUID, user_id: uuid.UUID) -> Folder | None:
        """The folder if it exists AND belongs to ``user_id``, else None."""
        ...

    async def list_children(self, user_id: uuid.UUID, parent_id: uuid.UUID | None) -> list[Folder]:
        """Sub-folders of ``parent_id`` (None = the root), sorted by name."""
        ...

    async def names_starting_with(
        self, user_id: uuid.UUID, parent_id: uuid.UUID | None, prefix: str
    ) -> set[str]:
        """Names of the sub-folders of ``parent_id`` that start with ``prefix``."""
        ...

    async def lineage(
        self, folder_id: uuid.UUID, user_id: uuid.UUID, max_depth: int
    ) -> list[tuple[uuid.UUID, str]]:
        """``(id, name)`` of the folder and its ancestors, root first; empty if unknown."""
        ...

    async def count_for_user(self, user_id: uuid.UUID) -> int:
        """Number of folders of the user."""
        ...

    def add(
        self, *, user_id: uuid.UUID, parent_id: uuid.UUID | None, name: str, created_at: datetime
    ) -> Folder:
        """Stage a new folder, saved when the unit of work commits."""
        ...


class FoldersUnitOfWork(Protocol):
    """One transaction over the folders table (see app.core.db.SqlUnitOfWork)."""

    folders: FolderRepository

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...


FoldersUnitOfWorkFactory = Callable[[], FoldersUnitOfWork]
