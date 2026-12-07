"""Unit tests of FolderService, WITHOUT a database (v0.7).

The service only knows its ports (app/modules/folders/ports.py). Here they
are implemented by small in-memory classes: the same business rules run,
but every "query" is a Python loop over a list. This is what the ports and
the Unit of Work pattern buy:

- these tests take microseconds and need no PostgreSQL;
- situations that are hard to provoke with a real database (two requests
  racing for the same name) are reproduced exactly.

The API tests (test_folders.py) still check the whole chain with the real
database; these tests pin down the business rules themselves.
"""

import uuid
from datetime import datetime

import pytest

from app.core.db import UniqueViolationError
from app.modules.folders.errors import FolderNameTakenError, FolderNotFoundError, FolderTooDeepError
from app.modules.folders.models import Folder
from app.modules.folders.policy import MAX_FOLDER_DEPTH, InvalidFolderNameError
from app.modules.folders.service import FolderService

ALICE = uuid.uuid4()
BOB = uuid.uuid4()


# --- In-memory fakes of the ports ----------------------------------------------------
class FakeFolderStore:
    """The "database": the committed folders."""

    def __init__(self) -> None:
        self.folders: list[Folder] = []
        self.transactions = 0  # how many units of work were opened


class FakeFolderRepository:
    """Implements ports.FolderRepository over a FakeFolderStore."""

    def __init__(self, store: FakeFolderStore, staged: list[Folder]) -> None:
        self.store = store
        self.staged = staged

    async def get_for_user(self, folder_id, user_id):
        return next((f for f in self.store.folders if f.id == folder_id and f.user_id == user_id), None)

    async def list_children(self, user_id, parent_id):
        children = [f for f in self.store.folders if f.user_id == user_id and f.parent_id == parent_id]
        return sorted(children, key=lambda f: f.name)

    async def names_starting_with(self, user_id, parent_id, prefix):
        return {
            f.name
            for f in self.store.folders
            if f.user_id == user_id and f.parent_id == parent_id and f.name.startswith(prefix)
        }

    async def lineage(self, folder_id, user_id, max_depth):
        path = []
        current = await self.get_for_user(folder_id, user_id)
        while current is not None and len(path) <= max_depth:
            path.insert(0, (current.id, current.name))
            current = (
                None if current.parent_id is None else await self.get_for_user(current.parent_id, user_id)
            )
        return path

    async def count_for_user(self, user_id):
        return sum(1 for f in self.store.folders if f.user_id == user_id)

    def add(self, *, user_id, parent_id, name, created_at: datetime) -> Folder:
        folder = Folder(
            id=uuid.uuid4(), user_id=user_id, parent_id=parent_id, name=name, created_at=created_at
        )
        self.staged.append(folder)
        return folder


class FakeFoldersUnitOfWork:
    """Implements ports.FoldersUnitOfWork: staged changes are applied at the
    "COMMIT" (end of the block without error) and dropped on error, and the
    UNIQUE (user_id, parent_id, name) constraint is checked at COMMIT, like
    PostgreSQL does."""

    def __init__(self, store: FakeFolderStore) -> None:
        self.store = store
        self.staged: list[Folder] = []

    async def __aenter__(self):
        self.store.transactions += 1
        self.folders = FakeFolderRepository(self.store, self.staged)
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        if exc is not None:
            return  # ROLLBACK: the staged folders are forgotten
        for new in self.staged:
            for old in self.store.folders:
                if (old.user_id, old.parent_id, old.name) == (new.user_id, new.parent_id, new.name):
                    raise UniqueViolationError('duplicate key violates "uq_folders_user_id_parent_id_name"')
        self.store.folders.extend(self.staged)


@pytest.fixture
def store() -> FakeFolderStore:
    return FakeFolderStore()


@pytest.fixture
def service(store) -> FolderService:
    return FolderService(uow_factory=lambda: FakeFoldersUnitOfWork(store))


# --- Tests ----------------------------------------------------------------------------
async def test_create_cleans_the_name_and_saves(service, store):
    """T-FSRV-01: the name is cleaned by the policy, the folder is saved once
    the unit of work ends (one transaction)."""
    folder = await service.create(ALICE, "  Photos 🌴  ", None)

    assert folder.name == "Photos 🌴"
    assert store.folders == [folder]
    assert store.transactions == 1


async def test_invalid_name_never_opens_a_transaction(service, store):
    """T-FSRV-02: an invalid name is refused before any database access."""
    with pytest.raises(InvalidFolderNameError):
        await service.create(ALICE, "a/b", None)
    assert store.transactions == 0


async def test_duplicate_name_fails_or_gets_a_free_name(service, store):
    """T-FSRV-03: a typed duplicate is refused (409); an uploaded one becomes "Photos (2)"."""
    await service.create(ALICE, "Photos", None)

    with pytest.raises(FolderNameTakenError):
        await service.create(ALICE, "Photos", None)
    renamed = await service.create(ALICE, "Photos", None, on_conflict="rename")

    assert renamed.name == "Photos (2)"
    assert sorted(f.name for f in store.folders) == ["Photos", "Photos (2)"]


async def test_parent_of_another_user_is_not_found(service, store):
    """T-FSRV-04: Bob cannot create a folder inside Alice's (404, as if it did not exist)."""
    alice_folder = await service.create(ALICE, "Private", None)

    with pytest.raises(FolderNotFoundError, match="Parent folder not found."):
        await service.create(BOB, "Intrusion", alice_folder.id)
    assert len(store.folders) == 1


async def test_depth_limit(service):
    """T-FSRV-05: a chain of MAX_FOLDER_DEPTH folders is allowed, one more is refused."""
    parent_id = None
    for level in range(1, MAX_FOLDER_DEPTH + 1):
        parent_id = (await service.create(ALICE, f"level {level}", parent_id)).id

    with pytest.raises(FolderTooDeepError, match=str(MAX_FOLDER_DEPTH)):
        await service.create(ALICE, "one too many", parent_id)


async def test_race_lost_at_commit_is_reported_as_name_taken(service, store, monkeypatch):
    """T-FSRV-06: two requests check the name at the same time and both see
    it free; the UNIQUE constraint stops the second at COMMIT, and the
    service reports it as "name taken", never as an internal error."""
    await service.create(ALICE, "Photos", None)

    async def nothing_taken(self, user_id, parent_id, prefix):
        return set()  # what the request that checked "just before" saw

    monkeypatch.setattr(FakeFolderRepository, "names_starting_with", nothing_taken)
    with pytest.raises(FolderNameTakenError):
        await service.create(ALICE, "Photos", None)
    assert [f.name for f in store.folders] == ["Photos"]


async def test_get_returns_the_breadcrumb(service):
    """T-FSRV-07: a folder comes with its path from the root (breadcrumb)."""
    courses = await service.create(ALICE, "Courses", None)
    year = await service.create(ALICE, "2026", courses.id)

    view = await service.get(ALICE, year.id)

    assert view.folder.id == year.id
    assert view.path == [(courses.id, "Courses"), (year.id, "2026")]
    with pytest.raises(FolderNotFoundError):
        await service.get(BOB, year.id)


async def test_public_api_for_the_files_module(service):
    """T-FSRV-08: exists() and count() answer for the caller only."""
    folder = await service.create(ALICE, "Docs", None)

    assert await service.exists(ALICE, folder.id) is True
    assert await service.exists(BOB, folder.id) is False
    assert await service.count(ALICE) == 1
    assert await service.count(BOB) == 0
    assert [f.name for f in await service.list_children(ALICE, None)] == ["Docs"]
    with pytest.raises(FolderNotFoundError):
        await service.list_children(BOB, folder.id)
