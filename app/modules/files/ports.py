"""What the files service needs from the outside world (ports).

Three ports, because the service coordinates three things it does not own:

- ``FilesUnitOfWork`` / ``FileRepository``: the index of the files, in
  PostgreSQL (adapter: ``repository.py``);
- ``FileStore``: the bytes, on the server's disk (adapter: ``storage.py``);
- ``FolderLookup``: the folders, owned by the folders module. Its
  ``FolderService`` fits this port as it is (structural typing): the files
  module only states the two questions it needs answered.

See ``app/modules/users/ports.py`` for what a port is and why it exists.
"""

import uuid
from collections.abc import AsyncIterable, Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import Protocol, Self

from app.modules.files.models import StoredFile


@dataclass(frozen=True)
class FileTotals:
    """Aggregates over all the files of one user."""

    count: int
    total_size: int
    vectorized: int


class FileRepository(Protocol):
    async def list_for_user(
        self, user_id: uuid.UUID, folder_id: uuid.UUID | None, limit: int
    ) -> list[StoredFile]:
        """The user's files in ``folder_id`` (None = the root), newest first."""
        ...

    async def totals_for_user(self, user_id: uuid.UUID) -> FileTotals:
        """Count, total size and files in the AI memory, over the whole cloud."""
        ...

    async def get_for_user(self, file_id: uuid.UUID, user_id: uuid.UUID) -> StoredFile | None:
        """The file if it exists AND belongs to ``user_id``, else None."""
        ...

    def add(
        self,
        *,
        file_id: uuid.UUID,
        user_id: uuid.UUID,
        folder_id: uuid.UUID | None,
        filename: str,
        file_path: str,
        mime_type: str,
        size: int,
        created_at: datetime,
    ) -> StoredFile:
        """Stage a new row, saved when the unit of work commits."""
        ...


class FilesUnitOfWork(Protocol):
    """One transaction over the files table (see app.core.db.SqlUnitOfWork)."""

    files: FileRepository

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...


FilesUnitOfWorkFactory = Callable[[], FilesUnitOfWork]


class FileStore(Protocol):
    """Where the bytes live (implemented by ``storage.FileStorage``)."""

    def relative_path_for(self, user_id: uuid.UUID, file_id: uuid.UUID) -> str:
        """``"<user_id>/<file_id>"``: the only way a path is ever built."""
        ...

    async def free_bytes(self) -> int:
        """Free space left on the disk of the storage folder."""
        ...

    async def save(self, relative_path: str, chunks: AsyncIterable[bytes]) -> int:
        """Write the chunks atomically; return the number of bytes written."""
        ...

    async def locate(self, relative_path: str) -> Path | None:
        """Absolute path of stored bytes, None if missing; raises UnsafePathError."""
        ...

    def delete(self, relative_path: str) -> None:
        """Remove stored bytes, if present (synchronous on purpose, see storage.py)."""
        ...


class FolderLookup(Protocol):
    """The two questions the files module asks the folders module."""

    async def exists(self, user_id: uuid.UUID, folder_id: uuid.UUID) -> bool: ...

    async def count(self, user_id: uuid.UUID) -> int: ...
