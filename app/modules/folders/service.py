"""Folders of the private cloud: business logic.

Folders are purely logical (they only exist in the database, see the
Folder model), so creating one involves no disk access at all. The rules
enforced here, before anything is written:

1. the name is cleaned and checked (``policy.py``);
2. the parent exists AND belongs to the caller (else: "not found");
3. the new folder would not be nested deeper than MAX_FOLDER_DEPTH;
4. no sibling has the same name: either the request is refused (409, a
   folder typed by the user) or a free name is chosen, "Photos (2)" (a
   folder UPLOADED from the computer, which must never merge into an
   existing one).

The database enforces the same invariants on its own (composite foreign
keys, UNIQUE NULLS NOT DISTINCT): if two requests race, the second INSERT
fails and is reported as "name taken" instead of creating a duplicate.

The service depends on ports only (``ports.py``): a factory of units of
work. It is the reference module of the v0.7 architecture: unit-tested
without a database in tests/modules/folders/test_service.py.

Errors are raised as domain exceptions (``errors.py``); the single handler
of ``app/core/error_handlers.py`` turns them into HTTP answers.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from app.core.db import UniqueViolationError
from app.modules.folders.errors import FolderNameTakenError, FolderNotFoundError, FolderTooDeepError
from app.modules.folders.models import Folder
from app.modules.folders.policy import MAX_FOLDER_DEPTH, clean_folder_name, first_free_name
from app.modules.folders.ports import FoldersUnitOfWorkFactory

OnConflict = Literal["fail", "rename"]


@dataclass(frozen=True)
class FolderView:
    """A folder and its path from the root (for the breadcrumb)."""

    folder: Folder
    path: list[tuple[uuid.UUID, str]]  # (id, name), root first, the folder itself last


class FolderService:
    def __init__(self, uow_factory: FoldersUnitOfWorkFactory) -> None:
        # A factory, not one unit of work: each operation opens its own
        # short transaction.
        self.uow_factory = uow_factory

    # --- Commands ----------------------------------------------------------------
    async def create(
        self,
        user_id: uuid.UUID,
        raw_name: str,
        parent_id: uuid.UUID | None,
        *,
        on_conflict: OnConflict = "fail",
    ) -> Folder:
        """Create a folder for ``user_id`` inside ``parent_id`` (None = the root).

        Raises InvalidFolderNameError, FolderNotFoundError (unknown parent),
        FolderTooDeepError or FolderNameTakenError.
        """
        name = clean_folder_name(raw_name)
        try:
            async with self.uow_factory() as uow:
                if parent_id is not None:
                    parent_path = await uow.folders.lineage(parent_id, user_id, MAX_FOLDER_DEPTH)
                    if not parent_path:
                        raise FolderNotFoundError("Parent folder not found.")
                    # The parent is at depth len(parent_path): its child one deeper.
                    if len(parent_path) + 1 > MAX_FOLDER_DEPTH:
                        raise FolderTooDeepError(MAX_FOLDER_DEPTH)

                taken = await uow.folders.names_starting_with(user_id, parent_id, name)
                if name in taken:
                    if on_conflict == "fail":
                        raise FolderNameTakenError(name)
                    name = first_free_name(name, taken)

                folder = uow.folders.add(
                    user_id=user_id, parent_id=parent_id, name=name, created_at=datetime.now(UTC)
                )
        except UniqueViolationError as exc:
            # Another request created the same name between our check and
            # our INSERT: the UNIQUE constraint caught it at COMMIT. Any other
            # database error is unexpected and is not hidden behind a "name taken".
            raise FolderNameTakenError(name) from exc
        return folder

    # --- Queries -----------------------------------------------------------------
    async def get(self, user_id: uuid.UUID, folder_id: uuid.UUID) -> FolderView:
        """One of the user's folders, with its path. Raises FolderNotFoundError."""
        async with self.uow_factory() as uow:
            folder = await uow.folders.get_for_user(folder_id, user_id)
            if folder is None:
                raise FolderNotFoundError()
            path = await uow.folders.lineage(folder_id, user_id, MAX_FOLDER_DEPTH)
        return FolderView(folder=folder, path=path)

    async def list_children(self, user_id: uuid.UUID, parent_id: uuid.UUID | None) -> list[Folder]:
        """Sub-folders of ``parent_id`` (None = the root), by name.

        An unknown parent is an error (404), not an empty list: the client
        must learn that the folder it shows no longer exists.
        """
        async with self.uow_factory() as uow:
            if parent_id is not None and await uow.folders.get_for_user(parent_id, user_id) is None:
                raise FolderNotFoundError()
            return await uow.folders.list_children(user_id, parent_id)

    # --- Used by other modules (public API) ----------------------------------------
    async def exists(self, user_id: uuid.UUID, folder_id: uuid.UUID) -> bool:
        """Does ``folder_id`` exist AND belong to ``user_id``? (files module:
        checks the destination of an upload, or the folder being listed)."""
        async with self.uow_factory() as uow:
            return await uow.folders.get_for_user(folder_id, user_id) is not None

    async def count(self, user_id: uuid.UUID) -> int:
        """Number of folders of the user (files module: summary of the cloud)."""
        async with self.uow_factory() as uow:
            return await uow.folders.count_for_user(user_id)
